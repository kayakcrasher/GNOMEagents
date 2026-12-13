# GNOMEagents

Small helpers. Big business. GNOMEagents are the workers of the GNOME stack:

| Repo | Role | Default port |
|---|---|---|
| [GNOMEbusiness](https://github.com/kayakcrasher/GNOMEbusiness) | CRM, job queue, approvals: hands out work | 8000 |
| [GNOMEdata](https://github.com/kayakcrasher/GNOMEdata) | Business documents and question answering | 8001 |
| **GNOMEagents** (this repo) | Workers that claim jobs and do them; Leadkeeper API | 8002 |

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
python -m pytest -q
```

## Run the whole stack

Put the three repos side by side, then use one terminal per service.

**1. GNOMEbusiness**, which hands out jobs:

```bash
cd GNOMEbusiness
export GNOME_ENV=development
python -m uvicorn app.main:app --port 8000
```

**2. Get an agent token.** In another terminal, with the same `GNOME_ENV`:

```bash
cd GNOMEbusiness
export GNOME_ENV=development
python -m app.admin_cli dev-setup --name "Demo Gnome Co"
```

Put the printed `token` into `GNOME_AGENT_TOKEN` in this repo's `.env`.

**3. Run a gnome:**

```bash
bin/smash doctor      # checks settings
bin/smash status      # is GNOMEbusiness up?
bin/smash agents      # who am I?
bin/smash heartbeat   # report in
bin/smash run         # claim and finish queued jobs
bin/smash jobs        # list jobs and results
```

To give the gnome something to do, queue a job with the same token:

```bash
curl -X POST localhost:8000/api/workstation/jobs \
  -H "Authorization: Bearer $GNOME_AGENT_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"kind":"lead:analyze","instructions":{"message":"Can I get a quote for weekly lawn care?"}}'
```

The worker handles `lead:analyze` and `lead:process` jobs. `lead:process`
results go to human review.

**4. Optional: knowledge-backed answers.** Start GNOMEdata, add documents
(see its README), then run this repo's Leadkeeper API:

```bash
cd GNOMEdata && python -m uvicorn app.main:app --port 8001
cd GNOMEagents && python -m uvicorn app.main:app --port 8002
curl -X POST 'localhost:8002/leadkeeper/process?collection_id=default' \
  -H 'content-type: application/json' \
  -d '{"name":"Sam","contact":"sam@example.com","message":"Do you install metal roofs?"}'
```

## Configuration

See `.env.example`. The main settings:

| Variable | Used for |
|---|---|
| `GNOMEBUSINESS_URL`, `GNOME_AGENT_TOKEN` | SMASH worker ↔ GNOMEbusiness |
| `GNOMEDATA_URL` | Leadkeeper ↔ GNOMEdata |
| `GNOME_MODEL_URL`, `GNOME_MODEL_NAME`, `GNOME_MODEL_KEY` | Coding and investigation agents (any OpenAI-compatible endpoint; default is local Ollama) |

`bin/smash` works from any directory, on Termux or a regular shell, and loads `.env` itself.
To call it as plain `smash`, add `bin/` to your `PATH`.
