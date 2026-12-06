"""Load study metadata from the database, or from ENA the first time."""

import csv
import io

import requests
from django.db import transaction

from .models import Experiment, Run, Sample, Study

# ENA's read-run report. One TSV row is one sequencing run.
ENA_FILEREPORT_URL = "https://www.ebi.ac.uk/ena/portal/api/filereport"

# These columns are the ones our models know how to store.
ENA_FIELDS = [
    "study_accession",
    "sample_accession",
    "sample_alias",
    "sample_title",
    "sample_description",
    "scientific_name",
    "tax_id",
    "collection_date",
    "country",
    "lat",
    "lon",
    "experiment_accession",
    "experiment_title",
    "library_strategy",
    "library_layout",
    "instrument_platform",
    "instrument_model",
    "run_accession",
    "read_count",
    "base_count",
    # Saved on the run's raw_metadata. The worker uses them to download FASTQ.
    "fastq_ftp",
    "fastq_md5",
]


class MetadataNotFound(Exception):
    """ENA has no read runs for this study accession."""


def get_or_fetch_study(study_accession):
    """Return the study and whether it was already stored.

    The second value is True when this call did not contact ENA.
    """
    existing = Study.objects.filter(
        study_accession=study_accession,
        status=Study.Status.COMPLETED,
    ).first()
    if existing is not None:
        return _load_study(existing), True

    rows = _fetch_rows(study_accession)
    study = _save_metadata(study_accession, rows)
    return _load_study(study), False


def _fetch_rows(study_accession):
    """Download the filereport and turn it into row dictionaries."""
    response = requests.get(
        ENA_FILEREPORT_URL,
        params={
            "accession": study_accession,
            "result": "read_run",
            "format": "tsv",
            "fields": ",".join(ENA_FIELDS),
        },
        timeout=60,
    )
    response.raise_for_status()

    rows = _parse_filereport(response.text)
    if not rows:
        # ENA answers with a header and no data rows when the accession is unknown.
        raise MetadataNotFound(study_accession)
    return rows


def _parse_filereport(text):
    """Read an ENA TSV. Rows without a run accession are ignored."""
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    if not reader.fieldnames or "run_accession" not in reader.fieldnames:
        return []

    rows = []
    for row in reader:
        run_accession = _text(row.get("run_accession"))
        sample_accession = _text(row.get("sample_accession"))
        experiment_accession = _text(row.get("experiment_accession"))
        if run_accession and sample_accession and experiment_accession:
            rows.append(row)
    return rows


def _save_metadata(study_accession, rows):
    """Write one study and the samples, experiments, and runs inside it.

    The searched accession is the lookup key, even if a row repeats it.
    Saving is one transaction so a failure does not leave a half-written study.
    """
    with transaction.atomic():
        study, _created = Study.objects.update_or_create(
            study_accession=study_accession,
            defaults={
                "status": Study.Status.COMPLETED,
                "error_message": "",
            },
        )
        for row in rows:
            sample = _save_sample(row)
            experiment = _save_experiment(study, sample, row)
            _save_run(experiment, row)
    return study


def _save_sample(row):
    lat = _text(row.get("lat"))
    lon = _text(row.get("lon"))
    sample, _created = Sample.objects.update_or_create(
        sample_accession=_text(row.get("sample_accession")),
        defaults={
            "alias": _clip(row.get("sample_alias"), 100),
            "title": _clip(row.get("sample_title"), 500),
            "description": _text(row.get("sample_description")),
            "scientific_name": _clip(row.get("scientific_name"), 300),
            "taxon_id": _optional_int(row.get("tax_id")),
            "collection_date": _clip(row.get("collection_date"), 50),
            "country": _clip(row.get("country"), 100),
            # The model stores coordinates as one string. The split values stay in attributes.
            "lat_lon": _clip(_lat_lon(lat, lon), 100),
            "attributes": {"lat": lat, "lon": lon},
            "raw_metadata": _columns(row, [
                "sample_accession",
                "sample_alias",
                "sample_title",
                "sample_description",
                "scientific_name",
                "tax_id",
                "collection_date",
                "country",
                "lat",
                "lon",
            ]),
        },
    )
    return sample


def _save_experiment(study, sample, row):
    experiment, _created = Experiment.objects.update_or_create(
        experiment_accession=_text(row.get("experiment_accession")),
        defaults={
            "study": study,
            "sample": sample,
            "title": _clip(row.get("experiment_title"), 500),
            "library_strategy": _clip(row.get("library_strategy"), 100),
            "layout": _clip(row.get("library_layout"), 20),
            "platform": _clip(row.get("instrument_platform"), 100),
            "instrument": _clip(row.get("instrument_model"), 200),
            "raw_metadata": _columns(row, [
                "experiment_accession",
                "experiment_title",
                "library_strategy",
                "library_layout",
                "instrument_platform",
                "instrument_model",
            ]),
        },
    )
    return experiment


def _save_run(experiment, row):
    run, _created = Run.objects.update_or_create(
        run_accession=_text(row.get("run_accession")),
        defaults={
            "experiment": experiment,
            "read_count": _optional_int(row.get("read_count")),
            "base_count": _optional_int(row.get("base_count")),
            # One ENA row describes one run, so the run keeps the full row.
            "raw_metadata": row,
        },
    )
    return run


def _load_study(study):
    """Load the study with its experiments, samples, and runs for the results page."""
    return Study.objects.prefetch_related(
        "experiments__sample",
        "experiments__runs__jobs",
    ).get(pk=study.pk)


def _columns(row, names):
    return {name: _text(row.get(name)) for name in names}


def _lat_lon(lat, lon):
    if lat and lon:
        return f"{lat}, {lon}"
    return lat or lon


def _text(value):
    if value is None:
        return ""
    return str(value).strip()


def _clip(value, limit):
    """Shorten a value so it fits the model's CharField."""
    return _text(value)[:limit]


def _optional_int(value):
    text = _text(value)
    if not text:
        return None
    return int(text)
