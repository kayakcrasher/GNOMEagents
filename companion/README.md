# Gnome companion

A personal gnome you chat with, as a Claude artifact you can install on your
laptop as an app. Just for fun; not part of the GNOMEagents worker.

Live: https://claude.ai/artifact/HEJ6yqX4pvDuZorfNxJdrA (private to its owner)

- **The Gnome**: chat uses Claude through the artifact's `sample`
  capability. It reads its memory notes before every reply and has two
  tools: `remember` (save a note) and `tiny_brain` (ask the tiny brain for
  babble).
- **Memory and chat history**: saved with the artifact's `db` under the
  viewer's private `data/users/<id>/` (profile/memories, chat, tinybrain,
  corpus). Nobody else, the owner included, can read another person's data.
- **Tiny brain lab**: a character-level neural network (MLP: embeddings,
  one tanh layer, softmax), trained in a Web Worker in the page on text you
  paste. Sizes: tiny (~6.5k params, 4-char context), small (~24k, 6),
  bigger (~56k, 8). Weights are saved 8-bit, one scale per tensor.
  It trains only on your own writing, never on Claude's replies.

- **Voice**: the Gnome reads its replies aloud in a Claude voice (`tts`;
  pick Rounded, Buttery, Airy or Glassy) and its mouth moves while it talks.
  The mic button uses `dictation`: talk, press again, and it sends. "Hear it"
  in the lab reads the tiny brain's babble aloud. Voice works in Chrome-type
  browsers and the Claude desktop app; elsewhere the page stays text-only.

Capabilities declared: `db`, `user`, `sample`, `desktop`, `tts`, `dictation`.

## Without Claude

The Gnome isn't tied to Claude. Run it on your own computer:

```bash
bin/smash gnome          # serves this folder at http://localhost:8765/
```

Open that link, go to the **Brain** tab and pick **Local model**. Any
OpenAI-compatible server works; with [Ollama](https://ollama.com):

```bash
ollama pull llama3.2     # once
ollama serve             # if it isn't already running
```

The default address `http://localhost:11434/v1` and model `llama3.2` then
just work. LM Studio (`http://localhost:1234/v1`) and llama.cpp's server work
the same way.

Running this way:

- Chats, memories and the tiny brain are saved in that browser
  (`localStorage`), separately from the copy inside Claude.
- Memory works by the model ending a reply with a `REMEMBER: ...` line,
  which the page saves and hides.
- Voice uses the browser's own speech (pitched up a little) and, in
  Chrome-type browsers, its speech recognition. Chrome's recognition sends
  audio to Google; skip the mic if you'd rather not.
- Inside Claude, the page can't reach your computer (pages there can't call
  other hosts), so the local brain only works from `smash gnome`.

`--host 0.0.0.0` makes it reachable from other devices on your network, such
as your phone; the default is this computer only.

## Testing OUTLAND

The Gnome can build and test OUTLAND for you:

```bash
bin/smash gnome --outland ~/OUTLAND
```

A **Workshop** tab appears. Press **Run tests**, or just say "run the OUTLAND
tests" in the chat. The Gnome configures (first time only), builds, runs
`ctest`, shows the live output, then tells you what broke in plain words,
out loud if voice is on. Recent runs are listed, and the reports are kept in
`.gnome/outland/`.

The server only runs that one fixed job (cmake build plus ctest) on that one
folder. It answers only its own page (a per-session token, plus host and
origin checks), so other websites you visit can't trigger it.

Without the page:

```bash
bin/smash outland --repo ~/OUTLAND             # build + test, streams output
bin/smash outland --no-build --explain --post  # ctest only; model explains; post to the team board
bin/smash outland --history
```

`OUTLAND_DIR` sets the default checkout. OUTLAND needs raylib 6 installed
(see its README).

## Editing

`index.html` is the whole app: plain HTML, CSS and JS, no build step. After
changing it, republish the artifact from this file.
