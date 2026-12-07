import requests
from django.shortcuts import render

from .forms import studyForm
from .services import MetadataNotFound, get_or_fetch_study


def metadata_search(request):
    """Search by study accession. Reuse the database before calling ENA."""
    if request.method == "POST":
        form = studyForm(request.POST)
        if form.is_valid(): #creates cleaned_data dictionary with validated data.
            study_accession = form.cleaned_data["study_accession"]
            try:
                study, from_database = get_or_fetch_study(study_accession)
            except MetadataNotFound:
                form.add_error(
                    "study_accession",
                    "Study accession does not exist.",
                )
            except requests.RequestException:
                form.add_error(
                    "study_accession",
                    "Could not reach ENA. Try again.",
                )
            else:
                return render(request, "metadata/results.html", {
                    "study": study,
                    "from_database": from_database,
                })
    else:
        form = studyForm()

    return render(request, "metadata/search.html", {"form": form})
