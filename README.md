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

```bash
./scripts/start.sh
```
