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

```bash
./scripts/start.sh
```
