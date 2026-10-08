# XRAS Package 2 deployment contract

These are repository requirements, not a claim that the live Render account has been configured.
No credentials belong in this document or in build metadata.

## Backend

- Use Python 3.10 or later (validated locally on 3.12). Install `backend/requirements.txt`.
- Set `XRAS_ENV=production` explicitly. `RENDER=true` also selects production when XRAS_ENV is absent.
- Supply MONGO_URL, DB_NAME, a random non-placeholder JWT_SECRET of at least 32 UTF-8 bytes,
  explicit HTTPS CORS_ORIGINS, and the existing storage initialization credential EMERGENT_LLM_KEY.
- INTEGRATION_PROXY_URL, when supplied, must be an HTTPS origin without credentials or path.
  The existing provider default is retained. Never weaken TLS or enable redirect following.
- Invalid critical config prevents import/startup. Mongo must respond to startup ping before seed runs.
  Existing seed password preservation and tenant/role checks remain in place.
- `/api/health/live` is process liveness. `/api/health/ready` returns 200 only when config,
  Mongo ping, and storage initialization are healthy; otherwise 503. No connection details or secrets are returned.
  The storage probe result is cached for 30 seconds and does not prove object read/write permissions.
- This repository blueprint defines only the existing frontend service. Configure the separate backend
  service's readiness health check in its deployment dashboard; no existing account settings were changed here.

## Upload / ingress

- Audio file limit remains 25 MiB. Total multipart body is capped at 26 MiB, including framing and fields.
- Content-Length is checked before parsing, and streamed bytes are counted independently.
- Body reception has a 60 second total deadline. Excess request size returns 413; timeout returns 408.
  Wrong upload Content-Type returns 415; missing file returns 422; existing file validation errors remain 400.
- Upload forms allow one file, 16 scalar fields, and 64 KiB per scalar part. Partial spooled files are closed on failure.
- Application limits bound one request; they do not replace aggregate ingress protection.
  Configure and verify a 26 MiB ingress body cap, a compatible body deadline, bounded concurrent uploads,
  per-client request/rate limits, and header limits in the chosen proxy/WAF. Render protection alone
  is not evidence that these specific limits exist. For example, use a separately controlled Nginx ingress
  or WAF if the current service does not expose the required controls.
- Uvicorn keep-alive timeout is not an upload body timeout. Worker count/concurrency and temp-disk capacity
  need load testing. Actual provider/network operation timeouts and ingress health-check deadlines must be tested.

## Frontend / Render

- One package manager: npm 11.19.0; Node 24.20.0. Run `npm ci && npm run build`.
  `.npmrc` enforces peer and engine checks. The npm lock is authoritative; yarn.lock is removed.
- Render invokes the exact npm 11.19.0 CLI through npx for both commands, so the Node installation's
  bundled npm version does not silently select a different installer.
- Set the public REACT_APP_BACKEND_URL to the real HTTPS backend origin in the Render frontend service.
  Do not place credentials or tokens in this value. Production builds intentionally do not load local dotenv files.
- The blueprint pins Node, disables Render's automatic install, builds current source, and publishes `frontend/build`.
  Apply/verify blueprint changes in the dashboard before relying on them. This task does not deploy.
- Builds clear old output, disable source maps/inline runtime, and write `build-meta.json` containing source SHA-256,
  git commit when available, dirty status, public backend origin, timestamp, app version, and Node version.
  A commit alone does not identify a dirty tree; use sourceSha256. Test builds with `.invalid` backend origins
  are test artifacts and must not be deployed.
- frontend/build is ignored and should not be added to Git. Render generates it from the deployed source.
- The HTML template contains no third-party or inline JavaScript. CSP permits bundled scripts only from self,
  API/media connections to the configured backend, and blob audio. Google Fonts CSS/fonts remain for the existing UI.
  Inline styles are required by existing Radix positioning and calendar styles; inline script/eval is prohibited.
- The HTML carries the generated resource CSP. Render must supply `frame-ancestors 'none'` as a response header,
  because that directive is not enforced through meta tags. Verify actual response headers after deployment.
- JWT remains in localStorage. Removing third-party JS reduces exposure but does not eliminate XSS/token theft risk.

## Storage

- Init, GET and PUT send `allow_redirects=False`; all 3xx responses fail with a generic 502.
  Even same-origin redirects are refused. Use the provider's canonical endpoint rather than weakening this policy.
- Existing 404 re-initialization behavior remains. Connect timeout is 5 seconds; read timeouts are 10 seconds for init,
  60 seconds for GET and 120 seconds for PUT. Requests read timeouts are inactivity limits, not a total-operation deadline.
- Verify canonical provider behavior and real read/write permissions in an isolated deployment before release.
  Live production storage was not used for these regression tests.

## Remaining scope

CRA/react-scripts and its older build-tool ecosystem remain; clean peer graph/build does not mean every transitive
package is modern or vulnerability-free. A tooling migration requires a separately reviewed package.
The final 2026-10-07 npm lock audit reported 84 dependency advisory entries: 0 critical, 53 high and 31 moderate.
These are dependency/advisory entries, not 84 independently proven XRAS exploits. Axios, react-router,
shell-quote, fast-uri and PostCSS had no remaining entries after the compatible updates.
Do not treat a successful install/build as a clean security audit. Review the remaining toolchain advisories
and plan a compatible build-tool migration before claiming full dependency security readiness.
A02, A10, C01-C03 and D01-D05 are not implemented by Package 2.
