# GNOMEagents

Small helpers. Big business.

GNOMEagents reads incoming customer messages ("leads") for a small
business, works out what each customer wants, and drafts a reply for a
person to approve. Nothing is ever sent to a customer automatically.

It has two parts:

- **Leadkeeper API**: a small web service. Post a lead to it and get back
  the lead's intent and priority, a recommended next step, and a draft
  reply grounded in the business's own documents.
- **SMASH workers** (`bin/smash`): background "gnomes" that take lead jobs
  from GNOMEbusiness, handle them (with an AI model if one is connected),
  and file each draft as an approval for a person to review.

GNOMEagents is one part of the GNOME stack:

| Repo | Role | Default port |
|---|---|---|
| [GNOMEbusiness](https://github.com/kayakcrasher/GNOMEbusiness) | CRM, job queue, approvals: hands out work | 8000 |
| [GNOMEdata](https://github.com/kayakcrasher/GNOMEdata) | Business documents and question answering | 8001 |
| **GNOMEagents** (this repo) | Workers that claim jobs and do them; Leadkeeper API | 8002 |

The Leadkeeper API runs on its own. GNOMEdata makes its drafts better,
and GNOMEbusiness is only needed for the SMASH workers.

## Contents

- [Requirements](#requirements)
- [Quick start: Leadkeeper API in five minutes](#quick-start-leadkeeper-api-in-five-minutes)
- [Configuration](#configuration)
- [API reference](#api-reference)
- [Run the whole stack](#run-the-whole-stack)
- [SMASH command reference](#smash-command-reference)
- [Model connections](#model-connections)
- [Security and data](#security-and-data)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Project status](#project-status)

## Requirements

- Python 3.10 or newer (tested on 3.13)
- Linux, macOS, Windows (WSL) or Termux on Android
- Optional: [GNOMEdata](https://github.com/kayakcrasher/GNOMEdata) for
  answers from the business's own documents
- Optional: an AI model (a free Groq key, or a local model through
  Ollama, LM Studio or llama.cpp) for the SMASH workers

## Quick start: Leadkeeper API in five minutes

```bash
git clone https://github.com/kayakcrasher/GNOMEagents.git
cd GNOMEagents
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and set an API key, so that only you can read the leads:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# put the result after GNOME_AGENTS_API_KEY= in .env
```

Start the API:

```bash
bin/smash serve                    # http://127.0.0.1:8002
```

In another terminal, send a lead (use your own key):

```bash
curl -X POST 'localhost:8002/leadkeeper/process' \
  -H 'X-API-Key: YOUR_KEY' \
  -H 'content-type: application/json' \
  -d '{"name":"Sam","contact":"sam@example.com","message":"Can I get a quote for weekly lawn care?"}'
```

You get back the saved lead, a draft reply and a decision. Without
GNOMEdata running, the reply comes from built-in rules and the response
says `"knowledge_available": false`. Start GNOMEdata with the business's
documents (see its README) to get answers grounded in them.

Interactive API docs are at http://127.0.0.1:8002/docs while the server
runs.

## Configuration

All settings are environment variables. `bin/smash` loads `.env` from
the repository root by itself; copy `.env.example` to start.

| Variable | Default | Used for |
|---|---|---|
| `GNOME_AGENTS_API_KEY` | empty (API open) | Key callers must send to the Leadkeeper API. Set it anywhere other than your own machine. |
| `GNOME_AGENTS_DB` | `data/gnome_agents.db` in this repo | SQLite file where the Leadkeeper API saves leads |
| `GNOMEDATA_URL` | `http://127.0.0.1:8001` | GNOMEdata server Leadkeeper asks for business knowledge |
| `GNOMEDATA_COLLECTION` | `default` | GNOMEdata collection the workers and the Leadkeeper API search |
| `GNOMEBUSINESS_URL` | `http://127.0.0.1:8000` | GNOMEbusiness server the SMASH workers take jobs from |
| `GNOME_AGENT_TOKEN` | none | Agent token from GNOMEbusiness (needed for workers only) |
| `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `HF_TOKEN`, `OPENAI_API_KEY`, `GEMINI_API_KEY` | none | Keys for hosted model connections (see [Model connections](#model-connections)) |
| `GNOME_MODEL_URL`, `GNOME_MODEL_NAME`, `GNOME_MODEL_KEY` | none | Single-model setup, used when no connections are saved |
| `GNOME_MODELS_FILE` | `.gnome/models.json` in this repo | Where saved model connections are kept |
| `GNOME_AGENT_MEMORY_DB` | `~/.gnome_agent_memory.db` | Workers' memory of earlier leads |

`bin/smash doctor` prints what is configured and whether GNOMEbusiness
and GNOMEdata can be reached.

## API reference

Every lead endpoint needs the API key when `GNOME_AGENTS_API_KEY` is set,
as `X-API-Key: <key>` or `Authorization: Bearer <key>`. A missing or wrong
key gets `401`. `/` and `/health` stay open for uptime checks.

| Method and path | What it does |
|---|---|
| `GET /` | Service name, agent and version |
| `GET /health` | `{"status": "green"}` when the service is up |
| `POST /leads` | Save a lead and classify it. Returns `201` with the saved lead. |
| `GET /leads` | All saved leads, newest first |
| `POST /leadkeeper/process[?collection_id=...]` | Save a lead, look up business knowledge in GNOMEdata, and return a draft reply and a decision |

A lead in the request body:

```json
{"name": "Sam", "contact": "sam@example.com", "message": "Do you install metal roofs?"}
```

`name` is 1 to 100 characters, `contact` 1 to 200 and `message` 1 to 2000.

`POST /leadkeeper/process` returns:

```json
{
  "lead": {"id": 1, "name": "Sam", "contact": "sam@example.com",
           "message": "Do you install metal roofs?", "status": "new",
           "intent": "general_inquiry", "priority": "normal",
           "confidence": 0.65, "recommended_action": "prepare_response",
           "created_at": "2027-01-04T15:00:00Z"},
  "draft_response": "Hi Sam, thanks for reaching out! We install metal roofing.",
  "knowledge_answer": "We install metal roofing.",
  "evidence": [{"source_name": "services.txt", "text": "We install metal roofing.", "score": 0.95}],
  "decision": {"action": "reply", "reason": "GNOMEdata supplied grounded business knowledge.",
               "requires_approval": true, "follow_up": false},
  "knowledge_available": true
}
```

- `intent` is `quote_request`, `customer_issue` or `general_inquiry`.
- `priority` is `high`, `sales` or `normal`.
- `decision.action` is `reply`, `request_details` or `escalate`.
  `requires_approval` is always `true`: a person reviews every draft.
- `knowledge_available` is `false` when GNOMEdata could not be reached
  or gave an unusable answer. The lead is still saved and the draft then
  comes from the built-in rules.

## Run the whole stack

Use this when you want background workers handling jobs from
GNOMEbusiness. Put the three repos side by side, then use one terminal
per service.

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

**3. Optional: GNOMEdata** for knowledge-backed drafts. Start it and add
documents (see its README):

```bash
cd GNOMEdata && python -m uvicorn app.main:app --port 8001
```

**4. Run a gnome:**

```bash
cd GNOMEagents
bin/smash doctor      # check settings and that the services answer
bin/smash work        # claim and handle jobs until stopped (Ctrl+C)
```

To give the gnome something to do, queue a job with the same token:

```bash
curl -X POST localhost:8000/api/workstation/jobs \
  -H "Authorization: Bearer $GNOME_AGENT_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"kind":"lead:analyze","instructions":{"message":"Can I get a quote for weekly lawn care?"}}'
```

The worker handles `lead:analyze` and `lead:process` jobs. `lead:process`
results go to human review in GNOMEbusiness.

### Autonomous gnomes

With a model connected (see [Model connections](#model-connections)),
Leadkeeper is a real agent. For each lead it decides its own steps:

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

## SMASH command reference

`bin/smash` works from any directory, on Termux or a regular shell, and
loads `.env` itself. To call it as plain `smash`, add `bin/` to your
`PATH`. Commands print JSON on standard output (the banner goes to
standard error), so you can pipe them, e.g. `bin/smash jobs | jq`.

| Command | What it does |
|---|---|
| `smash serve [--host H] [--port P]` | Start the Leadkeeper API (default `127.0.0.1:8002`) |
| `smash doctor` | Show settings and whether GNOMEbusiness and GNOMEdata answer. Exits 1 without an agent token. |
| `smash work [--interval S] [--max-interval S]` | Keep claiming and handling jobs until stopped |
| `smash run` | Handle one queued job, then exit |
| `smash status` | Is GNOMEbusiness up? |
| `smash agents` | Which agent this token belongs to |
| `smash heartbeat` | Report in to GNOMEbusiness |
| `smash jobs` | List jobs and results |
| `smash models ...` | Manage AI model connections (below) |
| `smash test` | Run the test suite (needs `requirements-dev.txt`) |

To serve on a network, use `bin/smash serve --host 0.0.0.0` behind a
reverse proxy that adds HTTPS, and set `GNOME_AGENTS_API_KEY`. `smash
serve` refuses any host other than localhost until that key is set.

If a gnome stops partway through a job (it crashed, or GNOMEbusiness was
down when it tried to finish), the job stays claimed. After 15 minutes
the same gnome takes it back and finishes it; a reply that was already
filed for review is kept, never filed twice.

## Model connections

Gnomes can use several AI models, tried in order. If one is rate-limited,
out of credit, offline or rejects a request, the next is used; if all
fail, the gnome falls back to keyword rules. A connection that failed for
a lasting reason is skipped for a while (rate limit: as the server asks or
60 s; bad key or no credit: 10 min; offline: 30 s).

```bash
bin/smash models presets          # built-in providers
bin/smash models add groq         # free tier; put GROQ_API_KEY=gsk_... in .env
bin/smash models test             # check every connection
bin/smash models list             # what is tried, in order
```

Connections are saved in `.gnome/models.json` (git-ignored). Keys are never
stored there, only the name of the `.env` variable that holds each one.

### Local AI (free, runs on your own computer)

Install [Ollama](https://ollama.com), LM Studio or llama.cpp's
`llama-server`, download a model (e.g. `ollama pull qwen2.5:14b`), then:

```bash
bin/smash models detect           # finds Ollama (11434), LM Studio (1234), llama.cpp (8080)
bin/smash models add ollama       # uses a model the server already has
```

To use a PC from your phone, start the server so the network can reach it
(Ollama: `OLLAMA_HOST=0.0.0.0 ollama serve`), find the PC's local IP, then:

```bash
bin/smash models detect --host 192.168.1.20
bin/smash models add ollama --host 192.168.1.20 --model qwen2.5:14b --name pc
```

### Order and fallbacks

```bash
bin/smash models order pc groq    # free local PC first, Groq when the PC is off
bin/smash models disable groq     # keep it saved but skip it
bin/smash models remove groq
```

Any other OpenAI-compatible server works too:

```bash
bin/smash models add custom --url http://host:8000/v1 --model my-model [--key-env MY_KEY]
```

Add `--no-json-mode` if a server rejects `response_format` (gnomes also
detect this and retry without it). Each job result records which
connection answered, e.g. `"model": "groq:qwen/qwen3.8-27b"`.

Tested with Groq's free tier: `qwen/qwen3.8-27b` (the preset default) works
well. Groq's `openai/gpt-oss-*` models do not: they insist on native tool
calling, which gnomes do not use yet.

## Security and data

- **Every reply needs a person's approval.** Neither the API nor the
  workers send anything to customers.
- **Set `GNOME_AGENTS_API_KEY`** whenever the API is reachable from
  anywhere but your own machine. Without it, anyone who can reach the
  port can read every saved lead, including customer contact details.
- **Use HTTPS** in front of the API (for example Caddy or nginx) when it
  is on a network. The API key travels in a header.
- **Leads are stored in SQLite** at `GNOME_AGENTS_DB`. Back the file up
  and delete it when a client's data is no longer needed.
- **Model keys stay in `.env`.** `.gnome/models.json` only stores the
  name of the variable that holds each key. `.env`, `.gnome/` and
  `data/*.db` are git-ignored.
- **Hosted models see lead text.** When a worker uses a hosted provider
  (Groq, OpenRouter, ...), the customer's message is sent to that
  provider. Use a local model if a client's data must stay on their
  machines.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `401 Missing or wrong API key` | Send the key from `.env` as `X-API-Key`, or unset `GNOME_AGENTS_API_KEY` for local testing |
| `"knowledge_available": false` | GNOMEdata is not running or not at `GNOMEDATA_URL`. Check with `bin/smash doctor`. |
| `SMASH ERROR: Agent token required` | Put a GNOMEbusiness agent token in `GNOME_AGENT_TOKEN` (see [Run the whole stack](#run-the-whole-stack)) |
| `SMASH ERROR: ... Connection refused` | GNOMEbusiness is not running at `GNOMEBUSINESS_URL` |
| Results say `"mode": "rules"` | No model is connected, or every model failed; see `fallback_reason` and run `bin/smash models test` |
| `No module named pytest` on `smash test` | `pip install -r requirements-dev.txt` |

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q          # or: bin/smash test
```

## Project status

Version 0.3.0. The Leadkeeper API, the SMASH workers and model
connections are the supported parts. The coding-agent modules under
`app/tools/` (codekeeper, coding workbench, patches, devops and related
files) are experimental: they are tested but not wired into `smash` or
the API yet.

## License

GNOMEagents is licensed under the [Apache License 2.0](LICENSE). You may
use, change and share it, including in commercial work, as long as you
keep the license and any copyright notices with it.
