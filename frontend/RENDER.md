# Existing Render frontend: xras-1

The root render.yaml describes frontend-only SPA rewrites. Merely adding this
file does not change an existing dashboard-managed service or deploy anything.
Do not create a duplicate service or change the backend service/environment.

In the existing xras-1 Static Site's Redirects/Rewrites settings, add the eight
rewrite entries from render.yaml, each with destination /index.html and action
Rewrite. This preserves /api/* and missing static asset 404s. Existing files
continue to be served normally. The / root already serves index.html.

If the existing service is already managed by a Blueprint, review/sync its
frontend routes instead. Preserve its existing environment variables and build
settings; no secrets belong in render.yaml. Future React page paths need matching
rewrite entries.

The frontend preview changes also require a normal frontend deployment after
review/commit/push. No deployment is triggered by this local change.

Verify direct navigation and refresh for /giris, /muzik and /cihazlar, and check
that /api/nonexistent on the frontend still returns 404. API requests continue
to use the separate backend configured in REACT_APP_BACKEND_URL.
