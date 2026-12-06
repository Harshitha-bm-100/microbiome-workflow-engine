from django.db import models
from django.db.models import Q

from metadata.models import Run

# A run may have only one job in these states. A failed job is not included,
# so it can be retried or replaced. The database constraint backs up the check
# in enqueue_run().
OPEN_JOB_STATUSES = [
    "queued",
    "fetching_metadata",
    "downloading",
    "validating",
    "qc",
    "taxonomy",
    "completed",
]


class WorkflowJob(models.Model):
    """One workflow run for a sequencing Run.

    The idempotency key stops a double submit from creating two jobs.
    `attempts` counts how many times a worker has picked the job up.
    Download retries are recorded as events and are not counted here.
    """

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        FETCHING_METADATA = "fetching_metadata", "Fetching metadata"
        DOWNLOADING = "downloading", "Downloading"
        VALIDATING = "validating", "Validating"
        QC = "qc", "QC"
        TAXONOMY = "taxonomy", "Taxonomy"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="jobs")
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.QUEUED)
    current_step = models.CharField(max_length=120, default="Queued")
    attempts = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True)
    idempotency_key = models.CharField(max_length=100, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["run"],
                condition=Q(status__in=OPEN_JOB_STATUSES),
                name="one_active_or_completed_job_per_run",
            ),
        ]

    def __str__(self):
        return f"{self.run.run_accession} ({self.status})"


class Artifact(models.Model):
    """A file produced by a job, such as a FASTQ or a report."""

    class Kind(models.TextChoices):
        FASTQ = "fastq", "FASTQ"
        QC = "qc", "QC"
        TAXONOMY = "taxonomy", "Taxonomy"

    job = models.ForeignKey(WorkflowJob, on_delete=models.CASCADE, related_name="artifacts")
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=30, choices=Kind.choices)
    path = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class JobEvent(models.Model):
    """A timestamped log line for a job."""

    job = models.ForeignKey(WorkflowJob, on_delete=models.CASCADE, related_name="events")
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return self.message
