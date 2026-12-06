import gzip
import hashlib
import json
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse

from metadata.models import Experiment, Run, Sample, Study

from .downloads import parse_fastq_locations
from .models import Artifact, WorkflowJob
from .pipeline import PipelineError, enqueue_run, process_next_job

FASTQ_TEXT = "@read1\nACGTACGT\n+\nIIIIIIII\n"


def make_run(raw_metadata=None):
    study = Study.objects.create(
        study_accession="PRJNA123456",
        status=Study.Status.COMPLETED,
    )
    sample = Sample.objects.create(sample_accession="SAMN00000001")
    experiment = Experiment.objects.create(
        experiment_accession="SRX0000001",
        study=study,
        sample=sample,
    )
    return Run.objects.create(
        run_accession="SRR0000001",
        experiment=experiment,
        raw_metadata=raw_metadata or {},
    )


def response_with(text="", chunks=None):
    response = Mock()
    response.text = text
    response.raise_for_status.return_value = None
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.iter_content = Mock(return_value=iter(chunks or []))
    return response


class JobRecordTests(TestCase):
    def test_submitting_a_run_creates_a_queued_job_and_event(self):
        run = make_run()

        response = self.client.post(reverse("start_job", args=[run.run_accession]))

        job = WorkflowJob.objects.get()
        self.assertRedirects(response, reverse("job_detail", args=[job.pk]))
        self.assertEqual(job.status, WorkflowJob.Status.QUEUED)
        self.assertEqual(job.idempotency_key, "run:SRR0000001")
        self.assertEqual(job.events.get().message, "Job queued.")
        self.assertEqual(job.artifacts.count(), 0)

        page = self.client.get(response.url)
        self.assertContains(page, "Job queued.")
        self.assertContains(page, "queued")

    def test_submitting_the_same_run_again_reuses_the_job(self):
        run = make_run()
        url = reverse("start_job", args=[run.run_accession])

        first = self.client.post(url)
        second = self.client.post(url)

        self.assertEqual(WorkflowJob.objects.count(), 1)
        self.assertEqual(first.url, second.url)


class FastqLocationTests(TestCase):
    def test_paired_files_keep_each_url_with_its_md5(self):
        pairs = parse_fastq_locations(
            "ftp.sra.ebi.ac.uk/a_1.fastq.gz;ftp://ftp.sra.ebi.ac.uk/a_2.fastq.gz",
            "AAA;BBB",
        )
        self.assertEqual(pairs, [
            ("https://ftp.sra.ebi.ac.uk/a_1.fastq.gz", "aaa"),
            ("https://ftp.sra.ebi.ac.uk/a_2.fastq.gz", "bbb"),
        ])

    def test_explicit_http_urls_are_not_rewritten(self):
        pairs = parse_fastq_locations("http://127.0.0.1:8765/reads.fastq.gz", "abc")
        self.assertEqual(pairs, [("http://127.0.0.1:8765/reads.fastq.gz", "abc")])

    def test_uneven_url_and_md5_lists_are_rejected(self):
        with self.assertRaises(PipelineError):
            parse_fastq_locations("ftp.example/a.fastq.gz", "aaa;bbb")


@override_settings(DATA_DIR=Path(tempfile.mkdtemp()))
class PipelineTests(TestCase):
    def setUp(self):
        self.fastq_bytes = gzip.compress(FASTQ_TEXT.encode())
        self.expected_md5 = hashlib.md5(self.fastq_bytes).hexdigest()

    def _serve(self, chunks):
        def fake_get(url, **kwargs):
            if "filereport" in url:
                text = (
                    "run_accession\tfastq_ftp\tfastq_md5\n"
                    f"SRR0000001\thttp://files.test/reads.fastq.gz\t{self.expected_md5}\n"
                )
                return response_with(text=text)
            return response_with(chunks=chunks)

        return fake_get

    @patch("workflows.downloads.requests.get")
    def test_worker_completes_qc_and_taxonomy(self, mock_get):
        mock_get.side_effect = self._serve([self.fastq_bytes])
        run = make_run()
        job, _created = enqueue_run(run)

        call_command("run_worker", "--once")

        job.refresh_from_db()
        self.assertEqual(job.status, WorkflowJob.Status.COMPLETED)
        self.assertEqual(job.current_step, "Completed")
        self.assertEqual(job.attempts, 1)
        self.assertEqual(job.error_message, "")
        self.assertEqual(job.run.raw_metadata["fastq_md5"], self.expected_md5)

        messages = list(job.events.order_by("id").values_list("message", flat=True))
        self.assertIn("Job queued.", messages)
        self.assertLess(messages.index("Worker picked up the job."), messages.index("Running QC."))
        self.assertLess(messages.index("Running QC."), messages.index("Running taxonomy."))
        self.assertEqual(messages[-1], "Job completed.")

        kinds = set(job.artifacts.values_list("kind", flat=True))
        self.assertEqual(kinds, {Artifact.Kind.FASTQ, Artifact.Kind.QC, Artifact.Kind.TAXONOMY})
        qc = Path(job.artifacts.get(kind=Artifact.Kind.QC).path).read_text()
        taxonomy = Path(job.artifacts.get(kind=Artifact.Kind.TAXONOMY).path).read_text()
        self.assertIn("1 reads, 8 bases", qc)
        self.assertIn("unclassified: 1", taxonomy)

        page = self.client.get(reverse("job_detail", args=[job.pk]))
        self.assertContains(page, "qc_report.txt")
        self.assertContains(page, "taxonomy_report.txt")
        download = self.client.get(reverse(
            "download_artifact",
            args=[job.artifacts.get(kind=Artifact.Kind.QC).pk],
        ))
        self.assertEqual(download.status_code, 200)
        self.assertIn(b"QC report", b"".join(download.streaming_content))

    @patch("workflows.downloads.requests.get")
    def test_md5_mismatch_fails_after_the_last_attempt(self, mock_get):
        mock_get.side_effect = self._serve([b"not-the-fastq"])
        job, _created = enqueue_run(make_run())

        process_next_job()

        job.refresh_from_db()
        self.assertEqual(job.status, WorkflowJob.Status.FAILED)
        self.assertIn("MD5 mismatch", job.error_message)
        self.assertIn("Stopped after 3 attempts", job.error_message)
        self.assertEqual(job.artifacts.count(), 0)
        self.assertEqual(mock_get.call_count, 4)

    @patch("workflows.downloads.requests.get")
    def test_missing_fastq_metadata_fails_clearly(self, mock_get):
        mock_get.return_value = response_with(text="run_accession\tfastq_ftp\tfastq_md5\n")
        job, _created = enqueue_run(make_run())

        process_next_job()

        job.refresh_from_db()
        self.assertEqual(job.status, WorkflowJob.Status.FAILED)
        self.assertIn("ENA did not provide a FASTQ file", job.error_message)

    @patch("workflows.pipeline.subprocess.run")
    @patch("workflows.downloads.requests.get")
    def test_a_failed_command_stops_the_job(self, mock_get, mock_run):
        mock_get.side_effect = self._serve([self.fastq_bytes])
        failed = Mock(returncode=1, stdout="", stderr="QC failed: bad file\n")
        mock_run.return_value = failed
        job, _created = enqueue_run(make_run({
            "fastq_ftp": "http://files.test/reads.fastq.gz",
            "fastq_md5": self.expected_md5,
        }))

        process_next_job()

        job.refresh_from_db()
        self.assertEqual(job.status, WorkflowJob.Status.FAILED)
        self.assertEqual(job.error_message, "QC failed: bad file")
        self.assertFalse(job.artifacts.filter(kind=Artifact.Kind.TAXONOMY).exists())
        self.assertTrue(job.artifacts.filter(kind=Artifact.Kind.FASTQ).exists())


class DuplicateJobTests(TestCase):
    def test_same_key_and_an_open_job_are_reused(self):
        run = make_run()

        first, first_created = enqueue_run(run, "client-key")
        second, second_created = enqueue_run(run, "client-key")
        third, third_created = enqueue_run(run, "another-key")

        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertFalse(third_created)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.pk, third.pk)
        self.assertEqual(WorkflowJob.objects.count(), 1)

    def test_database_rejects_a_second_open_job(self):
        run = make_run()
        WorkflowJob.objects.create(
            run=run,
            idempotency_key="first",
            status=WorkflowJob.Status.COMPLETED,
        )
        with self.assertRaises(IntegrityError):
            WorkflowJob.objects.create(
                run=run,
                idempotency_key="second",
                status=WorkflowJob.Status.QUEUED,
            )


@override_settings(DATA_DIR=Path(tempfile.mkdtemp()))
class ApiTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("lab", password="secret")
        token_response = self.client.post(
            reverse("api_token"),
            data=json.dumps({"username": "lab", "password": "secret"}),
            content_type="application/json",
        )
        self.assertEqual(token_response.status_code, 200)
        token = token_response.json()["token"]
        self.auth = {"HTTP_AUTHORIZATION": f"Token {token}"}
        self.run = make_run()

    def test_workflow_endpoints_require_authentication(self):
        response = self.client.post(
            reverse("api_submit_workflow"),
            data=json.dumps({"run_accession": self.run.run_accession}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 401)

    def test_authenticated_user_can_submit_monitor_and_reuse(self):
        url = reverse("api_submit_workflow")
        body = json.dumps({
            "run_accession": self.run.run_accession,
            "idempotency_key": "lab-1",
        })

        created = self.client.post(url, data=body, content_type="application/json", **self.auth)
        duplicate = self.client.post(url, data=body, content_type="application/json", **self.auth)

        self.assertEqual(created.status_code, 201)
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(created.json()["id"], duplicate.json()["id"])
        self.assertEqual(created.json()["status"], "queued")
        self.assertEqual(created.json()["progress"], 0)
        self.assertEqual(created.json()["logs"][0]["message"], "Job queued.")

        detail = self.client.get(reverse("api_job_detail", args=[created.json()["id"]]), **self.auth)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["error_message"], "")
        self.assertEqual(detail.json()["run_accession"], self.run.run_accession)

    def test_retry_reuses_verified_files_and_repeats_the_failed_step(self):
        job, _created = enqueue_run(self.run)
        fastq_path = Path(settings.DATA_DIR) / "jobs" / str(job.pk) / "fastq" / "reads.fastq.gz"
        qc_path = Path(settings.DATA_DIR) / "jobs" / str(job.pk) / "output" / "qc_report.txt"
        fastq_path.parent.mkdir(parents=True)
        qc_path.parent.mkdir(parents=True)
        fastq_path.write_bytes(gzip.compress(FASTQ_TEXT.encode()))
        qc_path.write_text("QC report\nreads.fastq.gz: 1 reads, 8 bases\n")
        Artifact.objects.create(job=job, name=fastq_path.name, kind=Artifact.Kind.FASTQ, path=str(fastq_path))
        Artifact.objects.create(job=job, name=qc_path.name, kind=Artifact.Kind.QC, path=str(qc_path))
        job.status = WorkflowJob.Status.FAILED
        job.error_message = "taxonomy failed"
        job.save()

        denied = self.client.post(reverse("api_job_retry", args=[job.pk]))
        self.assertEqual(denied.status_code, 401)

        retried = self.client.post(reverse("api_job_retry", args=[job.pk]), **self.auth)
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json()["status"], "queued")

        with patch("workflows.downloads.requests.get") as mock_get:
            process_next_job()
            mock_get.assert_not_called()

        job.refresh_from_db()
        self.assertEqual(job.status, WorkflowJob.Status.COMPLETED)
        messages = list(job.events.values_list("message", flat=True))
        self.assertIn("Reusing FASTQ files that already passed MD5 validation.", messages)
        self.assertIn("Reusing QC report.", messages)
        self.assertIn("Running taxonomy.", messages)
        self.assertNotIn("Downloading reads.fastq.gz (attempt 1 of 3).", messages)

        artifacts = self.client.get(reverse("api_job_artifacts", args=[job.pk]), **self.auth)
        self.assertEqual(artifacts.status_code, 200)
        names = {item["name"] for item in artifacts.json()}
        self.assertEqual(names, {"reads.fastq.gz", "qc_report.txt", "taxonomy_report.txt"})
        download_url = next(item["download_url"] for item in artifacts.json() if item["kind"] == "taxonomy")
        blocked = self.client.get(download_url)
        self.assertEqual(blocked.status_code, 401)
        downloaded = self.client.get(download_url, **self.auth)
        self.assertEqual(downloaded.status_code, 200)
        self.assertIn(b"Taxonomy report", b"".join(downloaded.streaming_content))

        again = self.client.post(reverse("api_job_retry", args=[job.pk]), **self.auth)
        self.assertEqual(again.status_code, 400)
