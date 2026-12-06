"""Run one queued job through download, validation, QC, and taxonomy.

Status order:
queued → fetching_metadata → downloading → validating → qc → taxonomy → completed

A failed step stores the error and sets the status to failed.
The web request only queues the job. This module runs in the worker.
"""

import os
import subprocess
import sys
from pathlib import Path

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .downloads import (
    DOWNLOAD_ATTEMPTS,
    PipelineError,
    download_to_temp,
    file_md5,
    filename_from_url,
    load_fastq_sources,
)
from .models import Artifact, JobEvent, WorkflowJob


def enqueue_run(run):
    """Queue a job for this run, or return the one that already exists."""
    key = f"run:{run.run_accession}"
    with transaction.atomic():
        job, created = WorkflowJob.objects.get_or_create(
            idempotency_key=key,
            defaults={
                "run": run,
                "status": WorkflowJob.Status.QUEUED,
                "current_step": "Queued",
            },
        )
        if created:
            JobEvent.objects.create(job=job, message="Job queued.")
    return job


def process_next_job():
    """Process the oldest queued job. Return it, or None if the queue is empty."""
    job = _claim_next_job()
    if job is None:
        return None
    run_job(job)
    return job


def run_job(job):
    """Move a claimed job through the remaining steps."""
    try:
        add_event(job, "Fetching FASTQ location.")
        sources = load_fastq_sources(job.run)
        names = ", ".join(
            filename_from_url(url, index)
            for index, (url, _md5) in enumerate(sources, start=1)
        )
        add_event(job, f"Found {len(sources)} FASTQ file(s): {names}.")

        verified = []
        for index, (url, expected_md5) in enumerate(sources, start=1):
            verified.append(_download_and_validate(job, url, expected_md5, index))

        _set_step(job, WorkflowJob.Status.QC, "Running QC", "Running QC.")
        _run_tool(job, "qc_fastq.py", "qc_report.txt", Artifact.Kind.QC, verified)

        _set_step(job, WorkflowJob.Status.TAXONOMY, "Running taxonomy", "Running taxonomy.")
        _run_tool(job, "taxonomy.py", "taxonomy_report.txt", Artifact.Kind.TAXONOMY, verified)

        job.status = WorkflowJob.Status.COMPLETED
        job.current_step = "Completed"
        job.error_message = ""
        job.finished_at = timezone.now()
        job.save()
        add_event(job, "Job completed.")
    except Exception as exc:
        _mark_failed(job, exc)


def add_event(job, message):
    JobEvent.objects.create(job=job, message=message)


def _claim_next_job():
    """Take the oldest queued job so the web request never does this work."""
    now = timezone.now()
    with transaction.atomic():
        job = (
            WorkflowJob.objects.select_related("run")
            .filter(status=WorkflowJob.Status.QUEUED)
            .order_by("created_at")
            .first()
        )
        if job is None:
            return None
        updated = WorkflowJob.objects.filter(
            pk=job.pk,
            status=WorkflowJob.Status.QUEUED,
        ).update(
            status=WorkflowJob.Status.FETCHING_METADATA,
            current_step="Fetching FASTQ metadata",
            attempts=F("attempts") + 1,
            started_at=now,
        )
    if updated != 1:
        return None
    job.refresh_from_db()
    add_event(job, "Worker picked up the job.")
    return job


def _download_and_validate(job, url, expected_md5, index):
    filename = filename_from_url(url, index)
    final_path = _job_dir(job) / "fastq" / filename
    last_error = f"Could not download {filename}."

    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        _set_step(
            job,
            WorkflowJob.Status.DOWNLOADING,
            "Downloading FASTQ",
            f"Downloading {filename} (attempt {attempt} of {DOWNLOAD_ATTEMPTS}).",
        )
        temp_path = None
        try:
            temp_path = download_to_temp(url, final_path.parent)
            _set_step(
                job,
                WorkflowJob.Status.VALIDATING,
                "Validating FASTQ",
                f"Checking MD5 for {filename} (attempt {attempt} of {DOWNLOAD_ATTEMPTS}).",
            )
            actual = file_md5(temp_path)
            if actual.lower() != expected_md5.lower():
                last_error = (
                    f"MD5 mismatch for {filename}. Expected {expected_md5}, got {actual}."
                )
                add_event(job, last_error)
                continue

            # Same directory as the temp file, so the move is atomic.
            os.replace(temp_path, final_path)
            temp_path = None
            Artifact.objects.create(
                job=job,
                name=filename,
                kind=Artifact.Kind.FASTQ,
                path=str(final_path),
            )
            add_event(job, f"Verified {filename} and saved it.")
            return final_path
        except requests.RequestException as exc:
            last_error = f"Could not download {filename}: {exc}"
            add_event(job, last_error)
        finally:
            if temp_path is not None:
                Path(temp_path).unlink(missing_ok=True)

    raise PipelineError(f"{last_error} Stopped after {DOWNLOAD_ATTEMPTS} attempts.")


def _run_tool(job, script_name, report_name, kind, fastq_paths):
    report_path = _job_dir(job) / "output" / report_name
    report_path.parent.mkdir(parents=True, exist_ok=True)
    script = Path(settings.BASE_DIR) / "scripts" / script_name
    completed = subprocess.run(
        [sys.executable, str(script), str(report_path), *[str(path) for path in fastq_paths]],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "command failed").strip()
        last_line = detail.splitlines()[-1] if detail else "command failed"
        raise PipelineError(last_line[:2000])

    Artifact.objects.create(
        job=job,
        name=report_name,
        kind=kind,
        path=str(report_path),
    )
    add_event(job, f"Saved {report_name}.")


def _set_step(job, status, current_step, message):
    job.status = status
    job.current_step = current_step
    job.save(update_fields=["status", "current_step", "updated_at"])
    add_event(job, message)


def _mark_failed(job, exc):
    message = str(exc).strip() or exc.__class__.__name__
    job.status = WorkflowJob.Status.FAILED
    job.current_step = "Failed"
    job.error_message = message[:2000]
    job.finished_at = timezone.now()
    job.save()
    add_event(job, f"Job failed: {job.error_message}")


def _job_dir(job):
    return Path(settings.DATA_DIR) / "jobs" / str(job.pk)
