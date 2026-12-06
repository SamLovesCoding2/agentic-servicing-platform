# Agent graph visualizer

A React + TypeScript + Vite page that shows how the platform routes a conversation. It runs fully offline: no backend, no API keys.

```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # type-check and production build
npm run lint
```

## Views

- **Graph**: the route simulator. Type an utterance and pick a channel and auth level to see which subgraph the deterministic router picks and why. Click a node to see its contract, tools and rules.
- **Implementation**: what is operational, wired, or running as a mock.
- **Roadmap**: milestones M1–M6 and what is left in each.

The router logic in `src/data.ts` mirrors the Python router in `taylor/`, so the simulator matches what the backend does.
