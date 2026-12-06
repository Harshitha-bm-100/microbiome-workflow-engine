"""Find a run's FASTQ files, download them, and check the MD5."""

import csv
import hashlib
import io
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests

# A bad download is tried again, then the job fails with the last error.
DOWNLOAD_ATTEMPTS = 3
CHUNK_SIZE = 256 * 1024

ENA_FILEREPORT_URL = "https://www.ebi.ac.uk/ena/portal/api/filereport"


class PipelineError(Exception):
    """A step failed. The message is saved on the job."""


def load_fastq_sources(run):
    """Return (url, md5) pairs for this run.

    Use the values saved with the run when they exist. Otherwise ask ENA
    and store them on the run for the next attempt.
    """
    raw = dict(run.raw_metadata or {})
    ftp = str(raw.get("fastq_ftp") or "").strip()
    md5 = str(raw.get("fastq_md5") or "").strip()
    if not ftp or not md5:
        ftp, md5 = fetch_ena_fastq(run.run_accession)
        raw["fastq_ftp"] = ftp
        raw["fastq_md5"] = md5
        run.raw_metadata = raw
        run.save(update_fields=["raw_metadata"])
    return parse_fastq_locations(ftp, md5)


def fetch_ena_fastq(run_accession):
    """Read the FASTQ URL and expected MD5 for one run from ENA."""
    try:
        response = requests.get(
            ENA_FILEREPORT_URL,
            params={
                "accession": run_accession,
                "result": "read_run",
                "format": "tsv",
                "fields": "run_accession,fastq_ftp,fastq_md5",
            },
            timeout=60,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise PipelineError(f"Could not reach ENA: {exc}") from exc

    rows = list(csv.DictReader(io.StringIO(response.text), delimiter="\t"))
    if not rows:
        raise PipelineError(f"ENA did not provide a FASTQ file for {run_accession}.")

    ftp = (rows[0].get("fastq_ftp") or "").strip()
    md5 = (rows[0].get("fastq_md5") or "").strip()
    if not ftp or not md5:
        raise PipelineError(f"ENA did not provide a FASTQ file for {run_accession}.")
    return ftp, md5


def parse_fastq_locations(ftp_value, md5_value):
    """Split ENA's semicolon-separated URL and MD5 lists."""
    urls = [as_https(part) for part in ftp_value.split(";") if part.strip()]
    checksums = [part.strip().lower() for part in md5_value.split(";") if part.strip()]
    if not urls:
        raise PipelineError("ENA did not provide a FASTQ file for this run.")
    if len(urls) != len(checksums):
        raise PipelineError(
            f"ENA listed {len(urls)} FASTQ files but {len(checksums)} MD5 checksums."
        )
    return list(zip(urls, checksums))


def as_https(value):
    """ENA publishes FTP paths. Download those over HTTPS.

    A URL that already says http:// or https:// is left unchanged.
    """
    text = value.strip()
    if text.startswith("https://") or text.startswith("http://"):
        return text
    if text.startswith("ftp://"):
        text = "https://" + text[len("ftp://"):]
        return text
    return "https://" + text


def download_to_temp(url, directory):
    """Stream the file to a temporary name in `directory`."""
    directory.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="fastq-", suffix=".part", dir=directory)
    os.close(fd)
    try:
        with requests.get(url, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()
            with open(temp_name, "wb") as handle:
                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    if chunk:
                        handle.write(chunk)
    except Exception:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return Path(temp_name)


def file_md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def filename_from_url(url, index):
    name = Path(urlparse(url).path).name
    return name or f"reads_{index}.fastq"
