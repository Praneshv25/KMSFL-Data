# Deploying The Elemental League to Google Cloud Run

This guide walks you end-to-end through deploying the site to Cloud Run.
You'll end up with:

- A **public** SvelteKit frontend at `https://ff-frontend-<hash>-uc.a.run.app`
  (or whatever region you pick).
- A **private** FastAPI backend at `https://ff-backend-<hash>-uc.a.run.app`,
  reachable only from the frontend's service account (via Google-signed ID
  tokens minted by the SvelteKit proxy at `/api/[...path]`).
- A **private** model server `ff-llm` (llama.cpp + an open-weights model on
  CPU) that only the backend can call. It powers Ask Madden; there is no
  paid AI API anywhere.
- All three services scale to zero when idle → free tier covers a hobby league.

Architecture:

```
browser ─────►  ff-frontend (public Cloud Run)
                   │   SvelteKit + hooks.server.ts (password gate)
                   │   /api/* proxied server-side →
                   ▼
                ff-backend (private Cloud Run, allow-unauth=false)
                   │   FastAPI + SQLite baked into image
                   │   /app/data/espn_fantasy.db
                   │   Ask Madden only →
                   ▼
                ff-llm (private Cloud Run, 4 vCPU / 8 GiB, max 1 instance)
                   │   llama.cpp server
                   ▼
                gs://<project>-ask-madden  (model file + monthly usage meter)
```

---

## 0. Prerequisites

- [ ] [gcloud CLI](https://cloud.google.com/sdk/docs/install) installed and
      current (`gcloud components update`). The deploy script uses
      `--add-volume` and `--startup-probe`, which old releases don't have.
- [ ] A GCP project with **billing enabled**. Cloud Run has a monthly free
      allowance that will cover this easily.
- [ ] `docker` is *not* required locally — all image builds happen in Cloud Build.

Authenticate once:

```bash
gcloud auth login
gcloud config set project <YOUR_PROJECT_ID>
```

---

## 1. Bootstrap (one-time)

Pick a project ID and a region, then enable APIs, create an Artifact Registry
repo, and stash your secrets in Secret Manager.

```bash
export PROJECT_ID=your-gcp-project
export REGION=us-central1
export REPO=elemental-league   # pick any name; override with REPO= when running deploy.sh

# Enable required services.
gcloud services enable \
    run.googleapis.com \
    cloudbuild.googleapis.com \
    artifactregistry.googleapis.com \
    secretmanager.googleapis.com \
    --project "$PROJECT_ID"

# Create the Docker repo that Cloud Build will push to.
gcloud artifacts repositories create "$REPO" \
    --project "$PROJECT_ID" \
    --repository-format=docker \
    --location="$REGION" \
    --description="Container images for The Elemental League"

# Stash the site password (the thing the login page asks for).
printf '%s' 'your-super-secret-passphrase' | \
    gcloud secrets create site-password \
        --project "$PROJECT_ID" \
        --data-file=- \
        --replication-policy=automatic

# Grant Cloud Run's runtime service account permission to READ the secret
# above. Without this, `gcloud run deploy --set-secrets ...` fails with
# "Permission denied on secret". The default runtime SA is the project's
# Compute Engine default SA.
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

gcloud secrets add-iam-policy-binding site-password \
    --project "$PROJECT_ID" \
    --member="serviceAccount:${RUNTIME_SA}" \
    --role="roles/secretmanager.secretAccessor"
```

> Note: if you ever rotate `site-password`, every logged-in browser is kicked
> out immediately because the auth cookie is HMAC-signed with that password.
> That's a feature, not a bug.

---

## 2. Deploy

The `deploy/deploy.sh` script does everything:

```bash
export PROJECT_ID=your-gcp-project
export REGION=us-central1
./deploy/deploy.sh model   # first time only: copies the model into Cloud Storage
./deploy/deploy.sh
```

What `./deploy/deploy.sh` does, in order:

0. Builds and deploys the **model server** `ff-llm` (private), mounting the
   model bucket. See [Ask Madden's model](#ask-maddens-model-self-hosted-free-tier).
1. `gcloud builds submit` the **backend** image from `backend/Dockerfile`
   (context = repo root so it can copy `data/espn_fantasy.db` into the image).
2. `gcloud run deploy ff-backend` with `--no-allow-unauthenticated` (private),
   pointed at `ff-llm`, and grants the backend `roles/run.invoker` on `ff-llm`.
3. Reads back the backend's HTTPS URL.
4. `gcloud builds submit` the **frontend** image from `frontend/Dockerfile`.
5. `gcloud run deploy ff-frontend` with `--allow-unauthenticated`, wiring
   `BACKEND_URL` and `BACKEND_AUDIENCE` env vars to the backend URL and
   attaching the `site-password` secret.
6. Prints the public frontend URL.

Redeploy individual services later:

```bash
./deploy/deploy.sh backend     # re-bake after rescraping the DB
./deploy/deploy.sh frontend    # after UI or hooks changes
./deploy/deploy.sh llm         # after changing llm/Dockerfile or the model
```

> If your Artifact Registry repo isn't named `kmsfl` (the default in
> `deploy.sh`), pass it in: `REPO=my-repo-name ./deploy/deploy.sh`.

### Why the backend uses `--ingress all` (not `internal`)

The backend is deployed with `--no-allow-unauthenticated` **and** `--ingress
all`. That pair reads "scary" but is actually the standard Cloud-Run-to-Cloud-Run
pattern:

- `--no-allow-unauthenticated` → IAM rejects every request without a valid
  Google-signed ID token whose audience matches the backend URL. Only
  principals with `roles/run.invoker` (see Step 3) can mint such tokens.
- `--ingress all` → accepts connections at the network layer from anywhere,
  but the IAM check above still runs first.

The tempting alternative, `--ingress internal-and-cloud-load-balancing`, will
**break the frontend → backend call** unless you also attach a Serverless VPC
connector to the frontend, because outbound traffic from a Cloud Run service
goes over the public internet by default. The symptom is a Google-Frontend
HTML `404 Page not found` on every `/api/*` call, with zero request logs on
the backend (the edge rejects before the container sees the request). If you
want ingress locked down further, provision a VPC connector and switch back.

### Ask Madden's model (self-hosted, free tier)

Ask Madden runs on an open-weights model served by
[llama.cpp](https://github.com/ggml-org/llama.cpp) in its own Cloud Run
service, `ff-llm`. Default model: Qwen3.5 4B (Apache 2.0), 4-bit GGUF, 2.7 GB.

How it stays inside the free tier:

- **CPU and memory.** Cloud Run's free tier is 180,000 vCPU-seconds and
  360,000 GiB-seconds a month, shared by **every project on the billing
  account**. While a question is being answered, three instances bill at
  once: `ff-llm` (4 vCPU / 8 GiB) plus the backend and frontend waiting on
  it (1 vCPU each). That is 6 vCPU-seconds per second, so the free tier
  covers 30,000 seconds (about 8 hours) of answering a month. Nothing bills
  between questions: all three scale to zero.
- **Usage guard.** The backend adds every second it waits on `ff-llm`
  (cold starts included) to `ask-madden-usage.json` in the bucket. Past
  `LLM_MONTHLY_BUDGET_SECONDS` (default 18,000, which is 60% of the free
  tier) Ask Madden answers "out of airtime" without calling the model until
  the next month. Change it with
  `LLM_MONTHLY_BUDGET_SECONDS=... ./deploy/deploy.sh backend`, and lower it
  if the billing account runs other Cloud Run services.
- **The guard fails closed.** On Cloud Run, if the guard isn't configured or
  the usage file can't be read or written, Ask Madden refuses to call the
  model instead of running unmetered.
- **One instance, request-based billing.** `ff-llm` is deployed with
  `--max-instances 1 --min-instances 0 --cpu-throttling`, so at most one
  instance exists and it only bills during a request or startup.
- **Bounded work per question.** Each question has a 240 s deadline, capped
  output length, and a 10 s limit on the SQL it runs.
- **Storage.** The model sits in Cloud Storage (5 GB free in `us-central1`,
  `us-east1`, `us-west1`), not in the container image. `deploy.sh model`
  refuses other regions and files over 4.5 GB.

What the guard does not cover:

- **Artifact Registry** stores 0.5 GB free, then $0.10 per GB a month. The
  `ff-llm` image is about 0.3 GB, and every redeploy of any service leaves
  the previous image behind. Add a cleanup policy so old images don't pile
  up (this removes the ability to roll back to an old revision's image):

  ```bash
  cat > /tmp/ar-cleanup.json <<'EOF'
  [{"name": "delete-untagged", "action": {"type": "Delete"},
    "condition": {"tagState": "untagged"}}]
  EOF
  gcloud artifacts repositories set-cleanup-policies "$REPO" \
      --project "$PROJECT_ID" --location "$REGION" \
      --policy /tmp/ar-cleanup.json --no-dry-run
  ```

  With three current images the repo sits near the 0.5 GB line, so expect
  it to be free or a cent or two a month.
- **Traffic to the public frontend** (the login page) bills like any Cloud
  Run service and is only bounded by `--max-instances 3`. This is unchanged
  from before.

Google has no hard spending cap, so the backstop belongs on the billing
account:

1. Create a [budget](https://cloud.google.com/billing/docs/how-to/budgets)
   of $1 on the project with email alerts, so any charge at all is noticed.
2. For a guarantee that nothing can ever be charged, make that budget
   [disable billing](https://cloud.google.com/billing/docs/how-to/disable-billing-with-notifications)
   when it trips. That takes the whole site offline until billing is
   re-enabled.

What to expect: a CPU model is slower than a hosted API. An answer takes
tens of seconds, and the first question after ~15 idle minutes also waits
for the model to load from the bucket.

**Measure it.** `scripts/eval_ask_madden.py` asks 16 league questions with
known answers and reports how many the model got right and how long each
took:

```bash
pip install -r backend/requirements.txt
LLM_BASE_URL="$(gcloud run services describe ff-llm --project "$PROJECT_ID" \
    --region "$REGION" --format='value(status.url)')" \
LLM_API_KEY="$(gcloud auth print-identity-token)" \
python scripts/eval_ask_madden.py
```

**Switch models.** Any chat GGUF on Hugging Face under 5 GB works:

```bash
export MODEL_REPO=unsloth/Qwen3-4B-Instruct-2507-GGUF
export MODEL_FILE=Qwen3-4B-Instruct-2507-Q4_K_M.gguf
./deploy/deploy.sh model && ./deploy/deploy.sh llm
```

Then delete the old file from the bucket so storage stays under 5 GB.

**Run it locally.** Start any OpenAI-compatible server (for example
`llama-server -hf unsloth/Qwen3.5-4B-GGUF:Q4_K_M`) and run the backend with
`LLM_BASE_URL=http://localhost:8080`.

### Cold starts and `--min-instances`

Both services default to `--min-instances 0`, so they scale to zero when
idle. The first request after ~15 minutes of inactivity pays a cold start
(~1–3 s for the Python backend, ~500 ms for the Node frontend). Everything
warm feels instant.

If you want the first visit of the day to be fast too, pin one instance warm.
The backend benefits most because it's the slower boot:

```bash
gcloud run services update ff-backend --region "$REGION" --min-instances 1
```

Rough cost: ~$5–8/month per warm 1-CPU / 512 MiB instance. Totally optional
for a hobby league.

---

## 3. Wire service-to-service auth

The frontend's SvelteKit proxy at `/api/[...path]` mints a Google-signed ID
token via the Cloud Run metadata server and sends it as `Authorization:
Bearer` when calling the backend. For that to be accepted, the frontend's
runtime service account needs the `roles/run.invoker` role on the backend:

```bash
# Find the frontend's service account.
FRONTEND_SA="$(gcloud run services describe ff-frontend \
    --project "$PROJECT_ID" --region "$REGION" \
    --format='value(spec.template.spec.serviceAccountName)')"

# If it's empty, Cloud Run uses the default Compute Engine SA.
if [[ -z "$FRONTEND_SA" ]]; then
    PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
    FRONTEND_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
fi

echo "Frontend runs as: $FRONTEND_SA"

# Grant Invoker on the private backend.
gcloud run services add-iam-policy-binding ff-backend \
    --project "$PROJECT_ID" \
    --region "$REGION" \
    --member="serviceAccount:${FRONTEND_SA}" \
    --role="roles/run.invoker"
```

You only do this once. If you ever recreate the backend, re-run the last
command.

> **Better hygiene (optional):** create a dedicated service account for the
> frontend instead of using the default Compute SA, then pass
> `--service-account=<sa-email>` on the `gcloud run deploy ff-frontend`
> command. The default is fine for a hobby app.

---

## 4. Verify

```bash
curl -I "$(gcloud run services describe ff-frontend \
    --project "$PROJECT_ID" --region "$REGION" \
    --format='value(status.url)')"
# Expect: 303 redirect to /login
```

Visit that URL in a browser, enter your `SITE_PASSWORD`, and the app should
light up. Data fetches are going through `/api/*` → SvelteKit proxy →
private backend — you can confirm by opening the Network tab and noticing
only same-origin requests.

---

## 5. Updating the SQLite DB

Because the DB is baked into the backend image, regenerating data is:

```bash
# locally: run your scrapers, verify data/espn_fantasy.db is updated
./deploy/deploy.sh backend
```

That's it — ~90 seconds for a rebuild.

---

## 6. Nuke it

```bash
gcloud run services delete ff-frontend --project "$PROJECT_ID" --region "$REGION"
gcloud run services delete ff-backend  --project "$PROJECT_ID" --region "$REGION"
gcloud run services delete ff-llm      --project "$PROJECT_ID" --region "$REGION"
gcloud storage rm --recursive "gs://${PROJECT_ID}-ask-madden"
gcloud artifacts repositories delete "$REPO" --project "$PROJECT_ID" --location "$REGION"
gcloud secrets delete site-password --project "$PROJECT_ID"
```

---

## Troubleshooting

- **`Permission denied on secret ...` during `gcloud run deploy`.** The
  Cloud Run runtime service account doesn't have
  `roles/secretmanager.secretAccessor` on the secret it's trying to read at
  startup. Re-run the `gcloud secrets add-iam-policy-binding` command
  in the Bootstrap block.
- **Frontend loads but API calls 403.** The frontend SA doesn't have
  `roles/run.invoker` on the backend — re-run Step 3.
- **Frontend API calls 401 with `invalid_token`.** `BACKEND_AUDIENCE` env var
  on the frontend must *exactly* match the backend's `https://…` URL. If you
  ever recreate the backend with a different hostname, redeploy the
  frontend.
- **Frontend API calls return a Google-Frontend HTML `404 Page not found`
  and the backend has no request logs.** The backend is rejecting the call
  at the network edge before IAM runs. Either the backend has
  `--ingress internal-and-cloud-load-balancing` without a VPC connector on
  the frontend (fix: `gcloud run services update ff-backend --ingress all`
  — IAM still keeps it private), or `BACKEND_URL` on the frontend points at
  a hostname that no longer exists.
- **Frontend API calls get redirected to `/login` even though you just
  logged in.** Usually a `google-auth-library` shape mismatch in the proxy.
  Versions ≥ 10 return a web `Headers` object from `getRequestHeaders()`;
  the proxy in `frontend/src/routes/api/[...path]/+server.ts` handles both
  that and the older plain-object return. If you bump the library and the
  `Authorization` header stops getting attached, revisit that handler.
- **Ask Madden says it couldn't reach the model.** Check `ff-llm`'s logs.
  If the container never becomes ready, the model file is probably missing
  from the bucket (run `./deploy/deploy.sh model`) or the runtime service
  account can't read the bucket (grant it `roles/storage.objectUser` on
  `gs://<project>-ask-madden`). A 403 from `ff-llm` means the backend's
  service account lacks `roles/run.invoker` on it; `./deploy/deploy.sh
  backend` re-applies that.
- **`./deploy/deploy.sh model` fails on the copy step.** The Cloud Build
  service account needs write access to the bucket
  (`roles/storage.objectUser`).
- **`unrecognized arguments: --add-volume` or `--startup-probe`.** Your
  gcloud is too old: `gcloud components update`.
- **Login redirects in a loop.** `SITE_PASSWORD` secret isn't attached to
  the frontend, or it changed since the browser's last visit — clear the
  `ff_auth` cookie and try again.
- **Huge Cloud Build upload.** Make sure `.gcloudignore` is at the repo
  root (it is in this repo) so gigabytes of `storyboard.pdf`,
  `legacy-dashboard/`, `sleeper_players.json`, etc. are skipped.
