from django.urls import path

from . import views

urlpatterns = [
    path("runs/<str:run_accession>/jobs/", views.start_job, name="start_job"),
    path("jobs/<int:job_id>/", views.job_detail, name="job_detail"),
    path("artifacts/<int:artifact_id>/", views.download_artifact, name="download_artifact"),
]
