# The Elemental League — Deployment Architecture

A private, password-gated SvelteKit app backed by a private FastAPI service,
deployed on **Google Cloud Run** with image builds in **Cloud Build**, images
stored in **Artifact Registry**, and secrets managed by **Secret Manager**.
End-to-end from `git push` to live site is ~90 seconds per service.

## Architecture at a glance

```
                       ┌─────────────────────────────────────────────┐
                       │               GCP Project                    │
                       │  kmsfl-483600  (region: us-central1)         │
 ┌─────────┐           │                                              │
 │ Browser │──HTTPS──► │  ┌──────────────────────────────────────┐   │
 └─────────┘           │  │ ff-frontend (Cloud Run, public)       │   │
                       │  │  SvelteKit + adapter-node             │   │
                       │  │  - hooks.server.ts (password gate)    │   │
                       │  │  - /api/[...path] server proxy        │───┼──► Secret Manager
                       │  └────────────────────┬─────────────────┘   │     └── site-password
                       │                       │                      │
                       │     ID token (audience = backend URL)        │
                       │                       │                      │
                       │                       ▼                      │
                       │  ┌──────────────────────────────────────┐   │
                       │  │ ff-backend (Cloud Run, private)       │   │
                       │  │  IAM: --no-allow-unauthenticated       │   │
                       │  │  FastAPI + SQLite (baked into image)   │   │
                       │  │  /app/data/espn_fantasy.db             │   │
                       │  └────────────────────┬─────────────────┘   │
                       │     ID token (Ask Madden only)               │
                       │                       ▼                      │
                       │  ┌──────────────────────────────────────┐   │
                       │  │ ff-llm (Cloud Run, private)           │   │
                       │  │  llama.cpp + open-weights model (CPU) │───┼──► Cloud Storage
                       │  │  4 vCPU / 8 GiB, max 1 instance        │   │     └── model .gguf,
                       │  └──────────────────────────────────────┘   │         usage meter
                       └─────────────────────────────────────────────┘
```

## GCP resources in use

| Resource | Name / ID | Purpose |
|---|---|---|
| Project | `kmsfl-483600` | All resources live here. |
| Region | `us-central1` | Single-region deploy. Cloud Run, Artifact Registry, and Cloud Build are all regional. |
| Artifact Registry repo | `us-central1-docker.pkg.dev/kmsfl-483600/kmsfl` | Stores the three Docker images: `ff-frontend`, `ff-backend` and `ff-llm` (the model file itself is in Cloud Storage, not in the image). |
| Cloud Run service (frontend) | `ff-frontend` | Public (`--allow-unauthenticated`), Node 20, 512 MiB / 1 vCPU, concurrency 80, max 3 instances, scale-to-zero. |
| Cloud Run service (backend) | `ff-backend` | Private (`--no-allow-unauthenticated`), Python 3.12, 512 MiB / 1 vCPU, concurrency 40, max 3 instances, scale-to-zero. `--ingress all` so the frontend's outbound public-internet traffic can reach it (IAM still gates it). |
| Cloud Run service (model) | `ff-llm` | Private. llama.cpp server for Ask Madden, 8 GiB / 4 vCPU, max 1 instance, scale-to-zero. Loads its model from the Cloud Storage bucket. Details in `deploy/DEPLOY.md`. |
| Cloud Storage (model) | `<project>-ask-madden` | Holds the model file (mounted read-only by `ff-llm`) and `ask-madden-usage.json`, the monthly usage meter the backend writes to stay inside the free tier. |
| Runtime service account | `64904892078-compute@developer.gserviceaccount.com` (default Compute SA) | All three services run as this SA. It holds `roles/run.invoker` on `ff-backend` and `ff-llm`, and `roles/secretmanager.secretAccessor` on `site-password`. |
| Secret Manager | `site-password` | Pulled in at container startup via Cloud Run's `--set-secrets` (projected as env var `SITE_PASSWORD`). |
| Cloud Build | ad-hoc builds | Ephemeral; each `gcloud builds submit` launches a VM, runs `docker build`, pushes to Artifact Registry. No persistent build cluster. |
| Cloud Storage | `kmsfl-483600_cloudbuild` | Auto-created by Cloud Build to stage source tarballs. |

Everything else (networking, TLS, autoscaling, HTTPS cert, `*.run.app` DNS) is
managed by Cloud Run. No VPC, no load balancer, no custom domain — deliberately
minimal.

## How a deploy runs end-to-end

Driver is `deploy/deploy.sh`. One command for all services, or target one (`backend`, `frontend`, `llm`):

```bash
PROJECT_ID=kmsfl-483600 REGION=us-central1 ./deploy/deploy.sh          # both
PROJECT_ID=kmsfl-483600 REGION=us-central1 ./deploy/deploy.sh backend  # only
PROJECT_ID=kmsfl-483600 REGION=us-central1 ./deploy/deploy.sh frontend # only
```

Per service it does:

1. **Source upload.** `gcloud builds submit` tarballs the repo (minus anything
   in `.gcloudignore`) and uploads to the `_cloudbuild` GCS bucket.
2. **Image build in Cloud Build.** Driven by
   `deploy/cloudbuild.<service>.yaml` which invokes
   `docker build -f <service>/Dockerfile -t <image-tag> .` with the repo root
   as context — critical for the backend since it `COPY`'s
   `data/espn_fantasy.db` into the image.
3. **Push to Artifact Registry.** Tag:
   `us-central1-docker.pkg.dev/kmsfl-483600/kmsfl/ff-<service>:latest`.
4. **Cloud Run deploy.** `gcloud run deploy` with service-specific flags:
   - Model server: `--no-allow-unauthenticated`, 4 vCPU / 8 GiB,
     `--max-instances 1`, model bucket mounted at `/models`.
   - Backend: `--no-allow-unauthenticated`, `--ingress all`, `LLM_BASE_URL`
     / `LLM_AUDIENCE` set to the model server URL.
   - Frontend: `--allow-unauthenticated`, reads the backend URL from the
     just-deployed backend revision, wires `BACKEND_URL` and
     `BACKEND_AUDIENCE` env vars, attaches
     `--set-secrets SITE_PASSWORD=site-password:latest`.
5. **Traffic cutover.** Cloud Run creates a new revision
   (e.g. `ff-frontend-00003-d7x`), routes 100% of traffic to it,
   decommissions the old one after draining.

Redeploying the backend after rescraping the DB is just
`./deploy/deploy.sh backend` — the image is rebuilt with the new SQLite file
inside.

## The containers

**Frontend** (`frontend/Dockerfile`, multi-stage Node 20-alpine):

- Stage 1: `npm ci`, `npm run build` (SvelteKit adapter-node emits
  `build/index.js` + a Node server), then `npm prune --omit=dev`.
- Stage 2: only `build/`, `node_modules/`, and `package.json` get copied in.
  Runs as non-root `app` user. Entrypoint: `node build`.

**Backend** (`backend/Dockerfile`, python:3.12-slim):

- Installs `backend/requirements.txt` + `uvicorn[standard]` + `gunicorn`.
- Copies `backend/` and `data/espn_fantasy.db` into the image.
- Runs as non-root `appuser`. Entrypoint:
  `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`.

Baking the DB into the image is a deliberate choice: the data is read-heavy,
small (~2 MB), and only refreshes when you rerun scrapers. Removes the need
for Cloud Storage + a download step at boot. Downside is image rebuilds on
every data refresh — acceptable because it's 90s.

## Request flow (logged-in user)

1. Browser hits `https://ff-frontend-uaselvsz3q-uc.a.run.app/`.
2. Cloud Run's Google Frontend terminates TLS and routes to a `ff-frontend`
   container.
3. SvelteKit's `hooks.server.ts` runs first. It checks the `ff_auth` cookie.
   If valid, `event.locals.authed = true` and `resolve(event)` proceeds.
4. The `+page.ts` `load` runs **on the server** (SSR). It fires
   `fetch('/api/seasons')`, `fetch('/api/teams?year=...')`, etc. in parallel.
5. Same-origin relative fetches in SvelteKit SSR are routed **in-process** to
   the matching route handler — here that's
   `src/routes/api/[...path]/+server.ts`. No network hop to the container's
   own public URL.
6. The proxy handler:
   - Mints a Google-signed **ID token** via
     `new GoogleAuth().getIdTokenClient(BACKEND_AUDIENCE)`. The token's `aud`
     claim is the backend URL; its `iss` is Google. In Cloud Run this is free
     and served by the metadata server at `169.254.169.254`.
   - Forwards the request to `${BACKEND_URL}/api/...` with
     `Authorization: Bearer <idtoken>`, plus most of the original headers
     minus hop-by-hop ones.
7. Cloud Run's Google Frontend on the backend side:
   - Validates the ID token signature (Google's JWKS).
   - Validates `aud` matches the backend service URL.
   - Checks that the token's subject (the frontend's runtime SA) has
     `roles/run.invoker` on `ff-backend`. It does.
   - Forwards to a `ff-backend` container.
8. FastAPI hits SQLite (local disk inside the container), returns JSON.
9. The proxy streams the response back. SvelteKit renders HTML and ships it.
10. The browser hydrates; client-side navigations go through the same proxy
    path, but as a real `fetch` carrying the `ff_auth` cookie.

All the browser ever sees is same-origin traffic to `ff-frontend`. The backend
URL is never exposed in client code or network calls.

## How login works

The auth story is deliberately simple — no OAuth, no user DB, no JWT library.
It's a single shared password for the whole site with a cryptographically
derived session cookie.

**The secret.** `SITE_PASSWORD` lives in Secret Manager (`site-password`) and
is projected into the frontend container as an env var at startup. The
backend has no knowledge of the site password.

**The cookie derivation** (`frontend/src/hooks.server.ts`):

```
token = HMAC-SHA256(key=SITE_PASSWORD, message="ff-site-auth-v1").hex()
```

This is deterministic per-password. Properties:

- The raw password never leaves the server. Only the derived token is stored
  client-side.
- Rotating `SITE_PASSWORD` in Secret Manager and redeploying invalidates
  every outstanding session immediately — the HMAC won't match anymore.
- Forging a valid cookie requires knowing `SITE_PASSWORD`, which is
  infeasible for any useful password length.
- There's no per-user state, no DB — the server is stateless w.r.t. auth.

**The form action** (`frontend/src/routes/login/+page.server.ts`):

1. User submits the login form (standard HTML form POST to `/login`).
2. Server reads `password` from the form, does a timing-safe compare against
   `env.SITE_PASSWORD`.
3. If correct, it HMAC-derives the token and sets a cookie:
   ```
   ff_auth=<64-char hex>; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000   (30 days)
   ```
4. Throws `redirect(303, next || "/")`. The `next` param is sanitized to
   ensure it starts with `/` and not `//` to prevent open-redirects.
5. If incorrect, returns `fail(401, ...)` which re-renders the form with an
   error.

**The middleware gate** (`handle` in `hooks.server.ts`) runs on every single
request:

1. Reads the `ff_auth` cookie, recomputes the expected HMAC, and does a
   **timing-safe compare** via `crypto.timingSafeEqual`.
2. If `pathname` is in `PUBLIC_PATHS` (just `/login`), or starts with
   `/_app/` (SvelteKit asset bundles) or `/favicon`, the request passes
   regardless.
3. Otherwise: if unauthed, `throw redirect(303, '/login?next=<encoded-original-path>')`.
4. If authed but visiting `/login`, bounce to `/`.
5. This means even `/api/*` calls without a valid cookie get 303'd to the
   login page — the proxy is never invoked and the backend is never called,
   saving CPU and billing.

**Threat model this does and doesn't cover:**

- Prevents casual access by someone who stumbles onto the URL.
- Cookie is `HttpOnly` + `Secure` + `SameSite=Lax`, which defuses CSRF
  (SvelteKit also has built-in CSRF checks on form POSTs) and XSS cookie
  theft.
- Rotation kicks everyone out without any DB or session-store work.
- No per-user identity — everyone who knows the password has the same access.
- No rate-limiting on the login endpoint. For a hobby site behind an obscure
  `*.run.app` URL with a strong password that's fine; if you ever wire up a
  real domain, add Cloud Armor or a simple in-memory rate limit.

## Scaling and cost

Both services default to `--min-instances 0`, so when nobody's on the site
the cluster size is genuinely zero. First visit of the day pays a cold start
— ~1–3 s for Python, ~500 ms for Node. Steady-state visits feel instant
because the SQLite DB is local to the container (no network query) and the
frontend SSRs the initial HTML with data already embedded.

Under load each service maxes at 3 instances; well under Cloud Run's free
tier with normal league usage. If cold starts become annoying,
`--min-instances 1` on the backend gets you a permanently-warm instance for
roughly $5–8/month.

## Files worth knowing about

- `deploy/deploy.sh` — the one-shot deploy script.
- `deploy/cloudbuild.backend.yaml`, `deploy/cloudbuild.frontend.yaml` —
  Cloud Build recipes.
- `deploy/DEPLOY.md` — step-by-step bootstrap + troubleshooting guide.
- `backend/Dockerfile`, `frontend/Dockerfile` — image definitions.
- `frontend/src/hooks.server.ts` — the auth middleware + HMAC cookie logic.
- `frontend/src/routes/login/+page.server.ts` — login form action.
- `frontend/src/routes/api/[...path]/+server.ts` — the SvelteKit → private
  backend proxy that injects ID tokens.
- `.gcloudignore`, `.dockerignore` — exclude `storyboard.pdf`, large JSON
  dumps, git history, etc. from uploads and image contexts.
