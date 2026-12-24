# centi-api

Agnostic Agent API for an assistant that is made to make life easier.

## Runtime

`CENTI_RUNTIME` selects where the models run. The default is `cloud`, so the current Render deploy keeps working with no config change.

| Value | What it uses |
| --- | --- |
| `cloud` (default) | OpenRouter. `CENTI_MODEL` defaults to `openrouter:gpt-5.5`. Needs `OPENROUTER_API_KEY`. Local Mem0 fact extraction uses `MEM0_MODEL` (default `openai/gpt-4.1-mini`) and embeddings use `openai/text-embedding-3-small` through OpenRouter. |
| `local` | Ollama on this machine. The agent and `complete()` use `qwen3.8:27b` unless `CENTI_MODEL` is set to another Ollama tag. Mem0 uses the same chat model for fact extraction and `nomic-embed-text` for embeddings (768 dimensions). `OPENROUTER_API_KEY` is not used. |

Local defaults:

- `CENTI_OLLAMA_HOST` — Ollama URL, default `http://localhost:11434`. `OLLAMA_HOST` is used if `CENTI_OLLAMA_HOST` is unset.
- `CENTI_MODEL` — Ollama tag, default `qwen3.8:27b`. The cloud default `openrouter:gpt-5.5` is ignored in local mode.
- `MEM0_MODEL` — local Mem0 chat model, defaulting to the same tag as `CENTI_MODEL`.
- `CENTI_EMBED_MODEL` — default `nomic-embed-text`.
- `CENTI_EMBED_DIMS` — default `768`.

A local run needs Ollama already serving those models, Python 3.12, `uv sync`, Slack and Google credentials as today, and `CENTI_RUNTIME=local`. Do not reuse a cloud Mem0 directory after switching modes: the embedding size changes from 1536 to 768.

```
CENTI_RUNTIME=local uv run python -m app.server
```
