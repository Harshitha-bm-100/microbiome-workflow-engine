from django.urls import path
from rest_framework.authtoken.views import obtain_auth_token

from . import api, views

urlpatterns = [
    path("runs/<str:run_accession>/jobs/", views.start_job, name="start_job"),
    path("jobs/<int:job_id>/", views.job_detail, name="job_detail"),
    path("artifacts/<int:artifact_id>/", views.download_artifact, name="download_artifact"),
    path("api/auth/token/", obtain_auth_token, name="api_token"),
    path("api/workflows/", api.SubmitWorkflowView.as_view(), name="api_submit_workflow"),
    path("api/jobs/<int:job_id>/", api.JobDetailView.as_view(), name="api_job_detail"),
    path("api/jobs/<int:job_id>/retry/", api.RetryJobView.as_view(), name="api_job_retry"),
    path("api/jobs/<int:job_id>/artifacts/", api.JobArtifactListView.as_view(), name="api_job_artifacts"),
    path(
        "api/artifacts/<int:artifact_id>/download/",
        api.ArtifactDownloadView.as_view(),
        name="api_artifact_download",
    ),
]
