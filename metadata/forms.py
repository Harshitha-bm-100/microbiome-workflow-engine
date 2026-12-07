from django import forms


class studyForm(forms.Form):
    # A plain form, not a ModelForm. ModelForm would reject an accession
    # that is already saved, and searching again is supposed to reuse that row.
    study_accession = forms.CharField(max_length=30, label="Study accession")

    #validate text
    #field-specific cleaning method that Django calls during validation to normalize and validate the accession along with parent class validation.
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
    
        
    