from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render

from metadata.models import Run

from .models import Artifact, WorkflowJob
from .pipeline import enqueue_run


def start_job(request, run_accession):
    """Create a queued job and return. The worker does the rest."""
    run = get_object_or_404(Run, run_accession=run_accession)
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    job, _created = enqueue_run(run)
    return redirect("job_detail", job_id=job.pk)


def job_detail(request, job_id):
    job = get_object_or_404(
        WorkflowJob.objects.select_related("run").prefetch_related("events", "artifacts"),
        pk=job_id,
    )
    in_progress = job.status not in (
        WorkflowJob.Status.COMPLETED,
        WorkflowJob.Status.FAILED,
    )
    return render(request, "workflows/job_detail.html", {
        "job": job,
        "in_progress": in_progress,
    })


def artifact_file(artifact):
    """Return the output file, or None if it is missing or outside the data directory."""
    path = Path(artifact.path).resolve()
    root = Path(settings.DATA_DIR).resolve()
    if root not in path.parents or not path.is_file():
        return None
    return path


def download_artifact(request, artifact_id):
    artifact = get_object_or_404(Artifact, pk=artifact_id)
    path = artifact_file(artifact)
    if path is None:
        raise Http404
    return FileResponse(path.open("rb"), as_attachment=True, filename=artifact.name)
