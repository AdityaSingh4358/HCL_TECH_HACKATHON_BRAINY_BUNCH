# ResolveIQ repository instructions

- Use [PROJECT_SPEC.md](PROJECT_SPEC.md) for the hackathon requirements and [ARCHITECTURE.md](ARCHITECTURE.md) for the application boundaries. Keep the brief's `FR-01` through `FR-09` requirements traceable as features are implemented.
- Follow the requested implementation step. Put the React, Vite, and Tailwind UI in `frontend/`. Put the Express application and SQLite access in `backend/`. Use JavaScript and ES modules in both packages.
- Treat FastAPI as a teammate-owned external REST service. Keep its base URL and any future credentials in Express configuration. Coordinate changes to shared API fields and preserve evidence references, confidence, and fallback states across the boundary.
- Enforce authorization in Express when implementing ticket, feedback, analytics, evidence, and audit features. Keep real ticket data and credentials out of fixtures and source control. Use `.env.example` for configuration keys and safe defaults.
- Keep the default frontend and backend ports at `5173` and `5000`. Update [README.md](README.md) when setup changes. Commit each package's lockfile when dependencies change.
- Verify frontend changes with `npm run build` from `frontend/`. For backend changes, start `backend/` and verify the liveness and readiness endpoints. Exercise changed features through their normal application entry points.
