# microbiome-workflow-engine

Local Django app. Development uses SQLite.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

`scripts/start.sh` applies migrations, starts the background worker, then starts the app at http://127.0.0.1:8000/.

Search for a study, then start a workflow for a run. The page returns as soon as the job is queued. The worker downloads and checks the FASTQ, then runs QC and taxonomy. The job page shows the status, log, and output files.

The API requires a token. Create a user with `python manage.py createsuperuser`, then request a token:

```bash
curl -X POST http://127.0.0.1:8000/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"username": "your-user", "password": "your-password"}'
```

Send `Authorization: Token <token>` to `POST /api/workflows/`, `GET /api/jobs/<id>/`, `POST /api/jobs/<id>/retry/`, `GET /api/jobs/<id>/artifacts/`, and `GET /api/artifacts/<id>/download/`. Submitting the same run again returns the existing job. Retry repeats only the steps that failed.

```bash
./scripts/start.sh
```
