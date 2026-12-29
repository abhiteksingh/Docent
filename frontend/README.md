# Docent frontend

Docent uses React, Vite, and Tailwind CSS. The routes live in
[`src/routes.js`](src/routes.js), workspace screens in
[`src/workspaces/`](src/workspaces/), and shared components in
[`src/components/`](src/components/).

Use Node.js 22.19.0, the version in [`.nvmrc`](../.nvmrc). From the repository
root, install dependencies from the lockfile and start Vite.

```bash
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open [http://localhost:5173](http://localhost:5173). See the [root README](../README.md)
for backend setup and [frontend build settings](../README.md#frontend-build-settings).

## Production build

Set the frontend build settings, then run this from the repository root.

```bash
npm --prefix frontend run build
```

Publish `frontend/dist`. Configure the static host to serve `index.html` for
client-side routes such as `/workspace/spaced-learning` while serving actual
asset files normally. If you proxy API requests on the same host, match those
requests before the frontend fallback.
