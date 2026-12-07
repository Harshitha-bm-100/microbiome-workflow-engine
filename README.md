# Microbiome Workflow Engine

A lab user searches for a study accession. The app loads the study from the European Nucleotide Archive (ENA) the first time, then reads it from the database after that. Starting a workflow for a run returns immediately with a queued job. A background worker downloads the FASTQ file, checks its MD5, then runs QC and a small taxonomy scan. The job page shows the status, the log, and the output files.

Development uses SQLite. No separate database server is required.

## What you need

- Python 3.13
- A network connection the first time a study is fetched from ENA

SQLite comes with Python. Downloaded FASTQ files and reports are written under `data/`, which is gitignored.

## Run the app

From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
```

Open two terminals, with the virtualenv active in both.

```bash
# terminal 1 — the site
python manage.py runserver
```

```bash
# terminal 2 — background downloads, QC, and taxonomy
python manage.py run_worker
```

Then open http://127.0.0.1:8000/. Stop each process with Ctrl+C.

Searching and starting a job do not wait for the download. The worker takes the oldest queued job and runs one job at a time. A workflow stays `queued` until the worker is running.

To create an API user:

```bash
python manage.py createsuperuser
```

### Pages

| URL | What |
| --- | --- |
| `/` | Search by study accession. A study already stored is loaded from the database. ENA is called only the first time. |
| `/runs/<accession>/jobs/` | POST. Queue a workflow for that run and redirect to the job page. |
| `/jobs/<id>/` | Status, current step, log, and output files. The page refreshes while the job is still running. |
| `/artifacts/<id>/` | Download one output file from the job page. |
| `/admin/` | Django admin for studies, runs, jobs, events, and artifacts. |

The search form accepts a BioProject accession such as `PRJNA123456` (11 characters) or a study accession such as `DRP000001`, `ERP000118`, or `SRP123456` (9 characters).

## Look at the tables

The database file is `db.sqlite3` in the project directory. It is gitignored.

```bash
sqlite3 db.sqlite3
```

List the tables, then read the ones this app writes.

```sql
.tables

SELECT id, study_accession, status, error_message, created_at
FROM metadata_study
ORDER BY id;

SELECT id, sample_accession, scientific_name, taxon_id, country
FROM metadata_sample
ORDER BY id;

SELECT id, experiment_accession, study_id, sample_id, library_strategy, layout, platform
FROM metadata_experiment
ORDER BY id;

SELECT id, run_accession, experiment_id, read_count, base_count
FROM metadata_run
ORDER BY id;

SELECT id, run_id, status, current_step, attempts, error_message, idempotency_key
FROM workflows_workflowjob
ORDER BY id;

SELECT id, job_id, created_at, message
FROM workflows_jobevent
ORDER BY id;

SELECT id, job_id, name, kind, path
FROM workflows_artifact
ORDER BY id;
```

`.quit` leaves `sqlite3`.

## Project details

### Metadata

`metadata/services.py` is the only place a study is fetched. `get_or_fetch_study()` returns the saved study when its status is `COMPLETED`. Otherwise it downloads ENA's read-run filereport, parses the TSV, and writes `Study`, `Sample`, `Experiment`, and `Run` rows in one transaction. One TSV row is one sequencing run. Sample and experiment values are reused when they repeat. `fastq_ftp` and `fastq_md5` are kept on the run's `raw_metadata` for the worker.

The search form is not a model form. A model form would reject an accession that is already saved, and searching again is supposed to reuse that row.

### The worker

`metadata/management/commands/run_worker.py` polls the queue. Run it in a second terminal beside `runserver`. `workflows/pipeline.py` moves a claimed job through:

`queued` → `fetching_metadata` → `downloading` → `validating` → `qc` → `taxonomy` → `completed`

A failed step stores the error and sets the status to `failed`. Each change is a `JobEvent` row. `python manage.py run_worker --once` processes a single queued job and exits.

### FASTQ download

`workflows/downloads.py` reads the FASTQ URL and expected MD5 from the run. If they were not saved with the study, it asks ENA and stores them. ENA's FTP paths are downloaded over HTTPS. A URL that already says `http://` or `https://` is left as it is. Paired reads are separated by semicolons, and each file keeps its own checksum.

The file is streamed into a temporary file in the destination directory, then hashed. A matching checksum is moved into `data/jobs/<id>/fastq/`. A mismatch or a network error is tried up to 3 times. The last error is saved on the job.

### QC and taxonomy

After a verified FASTQ file exists, the worker runs two commands with `subprocess`:

- `scripts/qc_fastq.py` counts reads and bases and writes `qc_report.txt`.
- `scripts/taxonomy.py` looks for a few fixed sequence signatures and writes `taxonomy_report.txt`. Reads that match none of them are counted as unclassified.

This taxonomy step is a prototype scan. It is not a reference database such as Kraken. Each report is saved as an `Artifact`.

### Duplicates and retries

`enqueue_run()` in `workflows/pipeline.py` runs inside `transaction.atomic()`. The same idempotency key always returns the existing job. A different key still returns the existing job when that run already has an active or completed job. Two database rules back this up: `idempotency_key` is unique, and `one_active_or_completed_job_per_run` allows only one queued, running, or completed job per run. A failed job is not covered by that second rule, so it can be retried.

`POST /api/jobs/<id>/retry/` queues a failed job again. The worker reuses FASTQ metadata already stored on the run, and reuses a FASTQ file that was saved after its MD5 matched. QC and taxonomy run again only when their report file is missing. A completed job cannot be retried.

### API

Every route except the token login requires `Authorization: Token <token>`. There is no token on a request, the response is **401**.

```bash
curl -X POST http://127.0.0.1:8000/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"username":"YOUR_USER","password":"YOUR_PASSWORD"}'
```

Submit a run that is already in the database:

```bash
curl -X POST http://127.0.0.1:8000/api/workflows/ \
  -H "Authorization: Token TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"run_accession":"DRR000001","idempotency_key":"lab-1"}'
```

The response is **201** when a job was created and **200** when an existing job was returned. `created` says which one happened.

| Method | Path | What |
| --- | --- | --- |
| POST | `/api/auth/token/` | Exchange username and password for a token |
| POST | `/api/workflows/` | Queue a run, or return the existing job. Body: `run_accession`, optional `idempotency_key`. |
| GET | `/api/jobs/{id}/` | Status, current step, progress, error, and log |
| POST | `/api/jobs/{id}/retry/` | Queue a failed job again. **400** if it is not failed. |
| GET | `/api/jobs/{id}/artifacts/` | Output files and their download links |
| GET | `/api/artifacts/{id}/download/` | Download one output file |

### Layout

```
workflow_engine/          settings and root urls
metadata/models.py        Study, Sample, Experiment, Run
metadata/services.py      fetch ENA metadata, or reuse the saved study
metadata/management/      run_worker
workflows/models.py       WorkflowJob, JobEvent, Artifact
workflows/pipeline.py     queue, duplicate check, retry, QC, taxonomy
workflows/downloads.py    stream a FASTQ file and check its MD5
workflows/api.py          authenticated REST endpoints
scripts/qc_fastq.py       read and base counts
scripts/taxonomy.py       prototype signature scan
data/                     downloaded FASTQ files and reports (gitignored)
```
