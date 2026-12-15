# codesense frontend

React 19, Vite 8 and TypeScript. Routing with TanStack Router, server data with TanStack Query, chat and profile state in Zustand. Styles are CSS Modules; charts are hand-built SVG using d3 for the maths.

## Run

Start the backend first (`make dev` from the repo root), then:

```bash
npm install
npm run dev      # http://localhost:5173, proxies /api and /ws to the API on :8000
npm run build    # type-check and production build
```

Optional settings: `VITE_API_URL` and `VITE_WS_URL` when the API is on another host, `VITE_SENTRY_DSN` for error reporting.

## Layout

- `src/pages`: Home, Profile, Compare and Admin
- `src/components/ai-components`: the components the chat can render. `src/lib/registry.ts` maps the `type` the model returns to one of them
- `src/hooks`: chat streaming (SSE over `fetch`), indexing progress (WebSocket), page meta tags
- `src/lib/api.ts`: API calls

See the [main README](../README.md) for how the whole system works.
