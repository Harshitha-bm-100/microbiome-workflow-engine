from django.db import models

# Create your models here.
class Study(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        FETCHING = "FETCHING", "Fetching"
        COMPLETED = "COMPLETED", "Completed"
        FAILED = "FAILED", "Failed"

    #represents SRA accession
    study_accession = models.CharField(max_length=30, unique=True)
    #study status
    status = models.CharField(max_length=20,choices=Status.choices, default=Status.PENDING)
    #failure message
    error_message = models.TextField(blank=True)
    #changes
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.study_accession

class Sample(models.Model):
    sample_accession = models.CharField(max_length=30, unique=True)
    alias = models.CharField(max_length=100, blank=True)
    title = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    scientific_name = models.CharField(max_length=300, blank=True)
    taxon_id = models.PositiveBigIntegerField(blank=True, null=True)
    collection_date = models.CharField(max_length=50, blank=True)
    country = models.CharField(max_length=100, blank=True)
    lat_lon = models.CharField(max_length=100, blank=True)
    attributes = models.JSONField(default=dict, blank=True)
    raw_metadata = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return self.sample_accession

class Experiment(models.Model):
    experiment_accession = models.CharField(max_length=30, unique=True)
    study = models.ForeignKey(
        Study,
        on_delete=models.CASCADE,
        related_name="experiments",
    )

    sample = models.ForeignKey(
        Sample,
        on_delete=models.CASCADE,
        related_name="experiments",
    )
    title = models.CharField(max_length=500, blank=True)
    library_strategy = models.CharField(max_length=100, blank=True)
    layout = models.CharField(max_length=20, blank=True)
    platform = models.CharField(max_length=100, blank=True)
    instrument = models.CharField(max_length=200, blank=True)
    raw_metadata = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return self.experiment_accession

class Run(models.Model):
    run_accession = models.CharField(max_length=30, unique=True)

    experiment = models.ForeignKey(
        Experiment,
        on_delete=models.CASCADE,
        related_name="runs",
    )

    read_count = models.PositiveBigIntegerField(null=True, blank=True)
    base_count = models.PositiveBigIntegerField(null=True, blank=True)
    raw_metadata = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return self.run_accession






    