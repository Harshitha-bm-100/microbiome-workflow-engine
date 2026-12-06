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
from django.db import IntegrityError, transaction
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
from .models import OPEN_JOB_STATUSES, Artifact, JobEvent, WorkflowJob


class RetryNotAllowed(Exception):
    """The job is not failed, so it cannot be retried."""


def enqueue_run(run, idempotency_key=None):
    """Queue a job, or return the one this request already created.

    The same idempotency key always returns the existing job. A different key
    still returns the existing job when that run already has an active or
    completed job. The check and insert share one transaction. Unique indexes
    reject a race that gets past the check.
    """
    key = (idempotency_key or f"run:{run.run_accession}").strip()
    try:
        with transaction.atomic():
            return _enqueue_in_transaction(run, key)
    except IntegrityError:
        existing = WorkflowJob.objects.filter(idempotency_key=key).first()
        if existing is not None:
            return existing, False
        match = _matching_job(run)
        if match is not None:
            return match, False
        raise


def retry_job(job):
    """Queue a failed job again. The worker repeats only the failed steps."""
    try:
        with transaction.atomic():
            current = WorkflowJob.objects.get(pk=job.pk)
            if current.status != WorkflowJob.Status.FAILED:
                raise RetryNotAllowed("Only a failed job can be retried.")
            if _matching_job(current.run) is not None:
                raise RetryNotAllowed("Another job for this run is already active or completed.")
            current.status = WorkflowJob.Status.QUEUED
            current.current_step = "Queued"
            current.error_message = ""
            current.finished_at = None
            current.save(update_fields=[
                "status",
                "current_step",
                "error_message",
                "finished_at",
                "updated_at",
            ])
            JobEvent.objects.create(
                job=current,
                message="Retry queued. Cached metadata and verified FASTQ files will be reused.",
            )
    except IntegrityError:
        raise RetryNotAllowed("Another job for this run is already active or completed.")
    return current


def process_next_job():
    """Process the oldest queued job. Return it, or None if the queue is empty."""
    job = _claim_next_job()
    if job is None:
        return None
    run_job(job)
    return job


def run_job(job):
    """Move a claimed job through the steps that are not already done.

    A retry keeps metadata already stored on the run, and keeps a FASTQ file
    that was saved after its MD5 matched. QC and taxonomy run only if their
    report file is missing.
    """
    try:
        verified = _reusable_fastq(job)
        if verified:
            add_event(job, "Reusing FASTQ files that already passed MD5 validation.")
        else:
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

        if _reusable_report(job, Artifact.Kind.QC):
            add_event(job, "Reusing QC report.")
        else:
            _set_step(job, WorkflowJob.Status.QC, "Running QC", "Running QC.")
            _run_tool(job, "qc_fastq.py", "qc_report.txt", Artifact.Kind.QC, verified)

        if _reusable_report(job, Artifact.Kind.TAXONOMY):
            add_event(job, "Reusing taxonomy report.")
        else:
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
            current_step="Starting",
            attempts=F("attempts") + 1,
            # Keep the original start time when this is a retry.
            started_at=job.started_at or now,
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


def _enqueue_in_transaction(run, key):
    existing = WorkflowJob.objects.filter(idempotency_key=key).first()
    if existing is not None:
        return existing, False
    open_job = _matching_job(run)
    if open_job is not None:
        return open_job, False
    job = WorkflowJob.objects.create(
        run=run,
        idempotency_key=key,
        status=WorkflowJob.Status.QUEUED,
        current_step="Queued",
    )
    JobEvent.objects.create(job=job, message="Job queued.")
    return job, True


def _matching_job(run):
    """Return an active or completed job for this run, if one exists."""
    return (
        WorkflowJob.objects.filter(run=run, status__in=OPEN_JOB_STATUSES)
        .order_by("created_at")
        .first()
    )


def _reusable_fastq(job):
    artifacts = list(job.artifacts.filter(kind=Artifact.Kind.FASTQ))
    if not artifacts:
        return []
    paths = []
    for artifact in artifacts:
        path = Path(artifact.path)
        if not path.is_file():
            add_event(job, f"{artifact.name} is missing, so the FASTQ files will be downloaded again.")
            job.artifacts.filter(kind=Artifact.Kind.FASTQ).delete()
            return []
        paths.append(path)
    return paths


def _reusable_report(job, kind):
    artifact = job.artifacts.filter(kind=kind).first()
    if artifact is None:
        return False
    if Path(artifact.path).is_file():
        return True
    add_event(job, f"{artifact.name} is missing and will be created again.")
    artifact.delete()
    return False


def _job_dir(job):
    return Path(settings.DATA_DIR) / "jobs" / str(job.pk)
