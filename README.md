# centi-api

Agnostic Agent API for an assistant that is made to make life easier.

## Runtime

`CENTI_RUNTIME` selects where the models run. The default is `cloud`, so the current Render deploy keeps working with no config change.

| Value | What it uses |
| --- | --- |
| `cloud` (default) | OpenRouter. `CENTI_MODEL` defaults to `openrouter:gpt-5.5`. Needs `OPENROUTER_API_KEY`. Local Mem0 fact extraction uses `MEM0_MODEL` (default `openai/gpt-4.1-mini`) and embeddings use `openai/text-embedding-3-small` through OpenRouter. |
| `local` | Ollama on this machine. The agent and `complete()` use `qwen3:8b` unless `CENTI_MODEL` is set to another Ollama tag. Mem0 uses the same chat model for fact extraction and `nomic-embed-text` for embeddings (768 dimensions). `OPENROUTER_API_KEY` is not used. |

Local defaults:

- `CENTI_OLLAMA_HOST` — Ollama URL, default `http://localhost:11434`. `OLLAMA_HOST` is used if `CENTI_OLLAMA_HOST` is unset.
- `CENTI_MODEL` — Ollama tag, default `qwen3:8b`. The cloud default `openrouter:gpt-5.5` is ignored in local mode.
- `MEM0_MODEL` — local Mem0 chat model, defaulting to the same tag as `CENTI_MODEL`.
- `CENTI_EMBED_MODEL` — default `nomic-embed-text`.
- `CENTI_EMBED_DIMS` — default `768`.

A local run needs Ollama already serving those models, Python 3.12, `uv sync`, Slack and Google credentials as today, and `CENTI_RUNTIME=local`. Do not reuse a cloud Mem0 directory after switching modes: the embedding size changes from 1536 to 768.

```
CENTI_RUNTIME=local uv run python -m app.server
```

## Laptop updater

On the self-hosted laptop, `scripts/centi-update.sh` fetches `origin/main` every 2 minutes. If the checkout is on `main`, the working tree is clean, and `main` is behind, it fast-forwards, runs `uv sync --frozen`, restarts the API, and checks `GET /health`. A dirty tree, a failed pull, a failed install, or a failed health check leaves or restores the previous running version. The script logs to `~/.local/state/centi/update.log` and does not print secrets.

Install the user timer, which does not need sudo:

```
install -m 755 scripts/centi-update.sh ~/.local/bin/centi-update
mkdir -p ~/.config/systemd/user
cp deploy/centi-update.service deploy/centi-update.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now centi-update.timer
```
