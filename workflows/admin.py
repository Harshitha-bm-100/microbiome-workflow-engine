from django.contrib import admin

from .models import Artifact, JobEvent, WorkflowJob


class JobEventInline(admin.TabularInline):
    model = JobEvent
    extra = 0


class ArtifactInline(admin.TabularInline):
    model = Artifact
    extra = 0


@admin.register(WorkflowJob)
class WorkflowJobAdmin(admin.ModelAdmin):
    list_display = ("id", "run", "status", "current_step", "attempts", "created_at")
    inlines = [JobEventInline, ArtifactInline]


admin.site.register(Artifact)
admin.site.register(JobEvent)
