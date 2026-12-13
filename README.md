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
bin/smash work        # keep running: claim and handle jobs until stopped (Ctrl+C)
bin/smash doctor      # checks settings, including the model
bin/smash status      # is GNOMEbusiness up?
bin/smash agents      # who am I?
bin/smash heartbeat   # report in
bin/smash run         # handle one queued job, then exit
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

## Autonomous gnomes

With a model configured (`GNOME_MODEL_URL`, `GNOME_MODEL_NAME`,
`GNOME_MODEL_KEY` in `.env`), Leadkeeper is a real agent. For each lead it
decides its own steps:

1. searches the business's documents in GNOMEdata (`knowledge.search`),
   optionally checks its memory of earlier leads (`memory.recall`) and the
   keyword classifier (`lead.classify`)
2. finishes with an intent, priority, summary and a draft reply that may
   only use facts it found

**Safety stays on the server.** The model only has read-only tools. Its
final answer is checked in code (allowed values, length, and any cited
source must be one it actually retrieved), then filed in GNOMEbusiness as
a `lead:review` approval proposal. Nothing reaches a customer until a
person approves it, and the agent's token only allows its granted scopes.
The lead text is passed to the model as untrusted data.

**Without a model, or when it fails,** the gnome falls back to the keyword
rules (still using GNOMEdata for the draft), so it keeps working. Each
result says `"mode": "model"` or `"mode": "rules"` (with a
`fallback_reason`).

`bin/smash work` logs one JSON line per event. It polls every
`--interval` seconds (default 5), backs off to `--max-interval` (default
60) when idle or when a service is down, and stops cleanly on Ctrl+C or
SIGTERM. Run several gnomes by giving each its own token.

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
