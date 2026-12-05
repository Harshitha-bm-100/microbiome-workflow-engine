from django import forms 
from django.forms import ModelForm
from .models import Study

class studyForm(ModelForm):
    class Meta:
        model = Study
        fields = ["study_accession"]

    
    #validate text
    def clean_study_accession(self):
        study_id = self.cleaned_data["study_accession"].strip().upper()

        if not study_id.isalnum():
            raise forms.ValidationError(
                "The accession must contain only letters and numbers."
            )

        if study_id.startswith("PRJ"):
            if len(study_id) != 11 or not study_id[5:].isdigit():
                raise forms.ValidationError(
                    "Enter a valid BioProject accession, such as PRJNA123456."
                )

        elif study_id.startswith(("SRP", "ERP", "DRP")):
            if len(study_id) != 9 or not study_id[3:].isdigit():
                raise forms.ValidationError(
                    "Enter a valid study accession, such as SRP123456."
                )

        else:
            raise forms.ValidationError(
                "The accession must begin with PRJ, SRP, ERP, or DRP."
            )

        return study_id
    
        
    