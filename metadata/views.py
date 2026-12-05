from django.shortcuts import render
from django.http import HttpResponse
from .forms import studyForm
from .services import fetch_metadata
import requests

def metadata_search(request):
    if request.method == 'POST':
        form = studyForm(request.POST)
        if form.is_valid():
            #check if it present in the database
            study_id = form.cleaned_data["study_id"]
            try:
                remote_data = fetch_metadata(study_id)
                return render(request, 'metadata/results.html', {'metadata': remote_data})
            except requests.RequestException:
                form.add_error("study_id", "Study accession does not exist.")
    else:
        form = studyForm()
    return render(request, 'metadata/search.html', {'form': form})



