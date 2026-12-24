# Deploying The Elemental League

The website runs on Google Cloud Run. A public, password-protected SvelteKit frontend calls a private FastAPI backend. The backend includes the league SQLite database and calls the Gemini Developer API for Ask Madden.

## Prerequisites

- A Google Cloud project with Cloud Run, Cloud Build, Artifact Registry and Secret Manager enabled.
- An Artifact Registry Docker repository named `kmsfl` in the selected region, or set `REPO` when deploying.
- Secret Manager secrets named `site-password` and `gemini-api-key`. The backend and frontend runtime service accounts need access to their respective secrets.
- The frontend runtime service account needs `roles/run.invoker` on the backend.
- A Gemini API project with access to the configured model and available quota or prepaid credits.

## Deploy

```bash
export PROJECT_ID=kmsfl-483600
export REGION=us-central1
./deploy/deploy.sh                 # backend and frontend
./deploy/deploy.sh backend         # backend and database only
./deploy/deploy.sh frontend        # frontend only
```

Ask Madden defaults to `gemini-helium`. To choose another supported Gemini model, set `GEMINI_MODEL` before deploying the backend. The API key remains in Secret Manager and is passed to the backend as `GEMINI_API_KEY`.

```bash
GEMINI_MODEL=gemini-helium ./deploy/deploy.sh backend
```

Verify the public frontend redirects to login, then sign in and try a question in Ask Madden. You can run the league SQL evaluation locally with `GEMINI_API_KEY=... python scripts/eval_ask_madden.py` after installing `backend/requirements.txt`. The evaluation makes real API calls and can incur charges.

Gemini billing is separate from the former self-hosted model's usage meter. Gemini API usage can incur token charges, including for model thinking. Check the current pricing and available credits in Google AI Studio. The Cloud Run model service and bucket from the earlier deployment are no longer used by this script. They must be managed separately if they are to be retained or removed.

The backend is private via IAM but uses `--ingress all` so the frontend can reach it using a Google-signed ID token. If the frontend receives 403 responses, check that its runtime service account has the invoker role on the backend and that `BACKEND_AUDIENCE` matches the backend URL.
