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

## Editing

`index.html` is the whole app: plain HTML, CSS and JS, no build step. After
changing it, republish the artifact from this file.
