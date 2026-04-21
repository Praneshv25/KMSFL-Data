#!/usr/bin/env bash
#
# One-shot deploy to Google Cloud Run for The Elemental League.
#
# Prerequisites (do these once, see deploy/DEPLOY.md):
#   1. gcloud CLI installed and `gcloud auth login` done.
#   2. A GCP project with billing enabled.
#   3. You've run the `Bootstrap (one-time)` block from DEPLOY.md to enable
#      APIs, create the Artifact Registry repo, and set SITE_PASSWORD in
#      Secret Manager.
#
# Usage:
#   export PROJECT_ID=your-gcp-project
#   export REGION=us-central1         # optional, default us-central1
#   ./deploy/deploy.sh                # builds + deploys both services
#   ./deploy/deploy.sh backend        # only redeploy backend
#   ./deploy/deploy.sh frontend       # only redeploy frontend
#
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?PROJECT_ID env var is required}"
REGION="${REGION:-us-central1}"
REPO="${REPO:-kmsfl}"
BACKEND_SERVICE="${BACKEND_SERVICE:-ff-backend}"
FRONTEND_SERVICE="${FRONTEND_SERVICE:-ff-frontend}"

AR_HOST="${REGION}-docker.pkg.dev"
BACKEND_IMAGE="${AR_HOST}/${PROJECT_ID}/${REPO}/${BACKEND_SERVICE}:latest"
FRONTEND_IMAGE="${AR_HOST}/${PROJECT_ID}/${REPO}/${FRONTEND_SERVICE}:latest"

# Move to repo root so Docker build contexts line up.
cd "$(dirname "$0")/.."

target="${1:-all}"

build_and_push_backend() {
    echo "=== Building backend image ==="
    gcloud builds submit \
        --project "${PROJECT_ID}" \
        --config deploy/cloudbuild.backend.yaml \
        --substitutions "_IMAGE=${BACKEND_IMAGE}" \
        .
}

deploy_backend() {
    echo "=== Deploying backend to Cloud Run (private) ==="
    gcloud run deploy "${BACKEND_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --image "${BACKEND_IMAGE}" \
        --platform managed \
        --no-allow-unauthenticated \
        --ingress all \
        --memory 512Mi \
        --cpu 1 \
        --concurrency 40 \
        --min-instances 0 \
        --max-instances 3 \
        --timeout 60 \
        --set-secrets "GEMINI_API_KEY=gemini-api-key:latest" \
        --set-env-vars "ALLOWED_ORIGINS="
}

build_and_push_frontend() {
    echo "=== Building frontend image ==="
    gcloud builds submit \
        --project "${PROJECT_ID}" \
        --config deploy/cloudbuild.frontend.yaml \
        --substitutions "_IMAGE=${FRONTEND_IMAGE}" \
        .
}

deploy_frontend() {
    echo "=== Reading backend URL for proxy wiring ==="
    local backend_url
    backend_url="$(gcloud run services describe "${BACKEND_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --format='value(status.url)')"
    if [[ -z "${backend_url}" ]]; then
        echo "ERROR: could not read ${BACKEND_SERVICE} URL. Deploy backend first." >&2
        exit 1
    fi
    echo "Backend is at: ${backend_url}"

    echo "=== Deploying frontend to Cloud Run (public) ==="
    gcloud run deploy "${FRONTEND_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --image "${FRONTEND_IMAGE}" \
        --platform managed \
        --allow-unauthenticated \
        --ingress all \
        --memory 512Mi \
        --cpu 1 \
        --concurrency 80 \
        --min-instances 0 \
        --max-instances 3 \
        --timeout 30 \
        --set-env-vars "BACKEND_URL=${backend_url},BACKEND_AUDIENCE=${backend_url}" \
        --set-secrets "SITE_PASSWORD=site-password:latest"

    echo
    echo "=== All done ==="
    gcloud run services describe "${FRONTEND_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --format='value(status.url)'
}

case "${target}" in
    backend)
        build_and_push_backend
        deploy_backend
        ;;
    frontend)
        build_and_push_frontend
        deploy_frontend
        ;;
    all)
        build_and_push_backend
        deploy_backend
        build_and_push_frontend
        deploy_frontend
        ;;
    *)
        echo "Unknown target: ${target} (expected 'backend', 'frontend', or 'all')" >&2
        exit 2
        ;;
esac
