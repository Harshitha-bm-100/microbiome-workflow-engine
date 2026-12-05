from django.urls import path
from . import views

urlpatterns = [
    path("", views.metadata_search, name="metadata_search"),
]