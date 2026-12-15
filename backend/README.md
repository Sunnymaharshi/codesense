# codesense backend

FastAPI API, Celery workers and the LangGraph agent, on Postgres with pgvector and Redis. Managed with `uv`.

Run everything with `make dev` from the repo root, and see the [main README](../README.md) for how the parts fit together.

## Layout

- `main.py`: app entry point (`uvicorn main:app`)
- `app/api`: routes, dependencies (admin key) and the WebSocket
- `app/workers`: Celery tasks for indexing, embedding and the agent
- `app/services`: GitHub client, health score, rate limiting
- `app/ai/rag`: chunking, embedding, retrieval and the streamed chat answer
- `app/ai/agent`: the LangGraph analysis agent
- `migrations`: Alembic

## Tests and lint

```bash
uv run pytest tests/      # no Docker or keys needed
uv run ruff check .
```

Set `TEST_DATABASE_URL` to an empty pgvector database to also run the two Postgres tests. That database gets wiped.
