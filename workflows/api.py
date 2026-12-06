"""Authenticated endpoints for starting, checking, and retrying jobs."""

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.views import APIView

from metadata.models import Run

from .models import Artifact, WorkflowJob
from .pipeline import RetryNotAllowed, enqueue_run, retry_job
from .views import artifact_file

# How far a normal status is through the pipeline, as a percentage.
PROGRESS = {
    WorkflowJob.Status.QUEUED: 0,
    WorkflowJob.Status.FETCHING_METADATA: 15,
    WorkflowJob.Status.DOWNLOADING: 40,
    WorkflowJob.Status.VALIDATING: 60,
    WorkflowJob.Status.QC: 75,
    WorkflowJob.Status.TAXONOMY: 90,
    WorkflowJob.Status.COMPLETED: 100,
}


class SubmitWorkflowView(APIView):
    def post(self, request):
        accession = str(request.data.get("run_accession") or "").strip()
        if not accession:
            return Response({"detail": "run_accession is required."}, status=400)

        run = Run.objects.filter(run_accession=accession).first()
        if run is None:
            return Response({"detail": "Run not found."}, status=404)

        raw_key = request.data.get("idempotency_key")
        if raw_key is None or str(raw_key).strip() == "":
            idempotency_key = None
        else:
            idempotency_key = str(raw_key).strip()
            if len(idempotency_key) > 100:
                return Response(
                    {"detail": "idempotency_key must be 100 characters or fewer."},
                    status=400,
                )

        job, created = enqueue_run(run, idempotency_key)
        payload = job_payload(job)
        payload["created"] = created
        return Response(payload, status=201 if created else 200)


class JobDetailView(APIView):
    def get(self, request, job_id):
        job = get_object_or_404(WorkflowJob.objects.select_related("run"), pk=job_id)
        return Response(job_payload(job))


class RetryJobView(APIView):
    def post(self, request, job_id):
        job = get_object_or_404(WorkflowJob, pk=job_id)
        try:
            job = retry_job(job)
        except RetryNotAllowed as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(job_payload(job))


class JobArtifactListView(APIView):
    def get(self, request, job_id):
        job = get_object_or_404(WorkflowJob, pk=job_id)
        return Response([
            artifact_payload(artifact, request)
            for artifact in job.artifacts.all()
        ])


class ArtifactDownloadView(APIView):
    def get(self, request, artifact_id):
        artifact = get_object_or_404(Artifact, pk=artifact_id)
        path = artifact_file(artifact)
        if path is None:
            raise Http404
        return FileResponse(path.open("rb"), as_attachment=True, filename=artifact.name)


def job_payload(job):
    if job.status == WorkflowJob.Status.FAILED:
        progress = _failed_progress(job)
    else:
        progress = PROGRESS[job.status]
    return {
        "id": job.pk,
        "run_accession": job.run.run_accession,
        "status": job.status,
        "current_step": job.current_step,
        "progress": progress,
        "attempts": job.attempts,
        "error_message": job.error_message,
        "idempotency_key": job.idempotency_key,
        "logs": [
            {"created_at": event.created_at.isoformat(), "message": event.message}
            for event in job.events.all()
        ],
    }


def artifact_payload(artifact, request):
    return {
        "id": artifact.pk,
        "name": artifact.name,
        "kind": artifact.kind,
        "download_url": request.build_absolute_uri(
            reverse("api_artifact_download", args=[artifact.pk])
        ),
    }


def _failed_progress(job):
    """Show how far the job got before it failed."""
    if job.artifacts.filter(kind=Artifact.Kind.QC).exists():
        return PROGRESS[WorkflowJob.Status.TAXONOMY]
    if job.artifacts.filter(kind=Artifact.Kind.FASTQ).exists():
        return PROGRESS[WorkflowJob.Status.QC]
    return PROGRESS[WorkflowJob.Status.FETCHING_METADATA]
