import requests

def fetch_metadata(study_accession):
    url = "https://www.ebi.ac.uk/ena/portal/api/filereport"

    response = requests.get(
        url, 
        params={"accession":study_accession, 
            "result":"read_run", 
            "format":"tsv",
            "fields":"all"
            }, 
        timeout = 30
    )

    response.raise_for_status()
    return response.text
