#!/usr/bin/env bash
# Build and deploy the frontend and Gemini-backed backend to Cloud Run.
set -euo pipefail
PROJECT_ID="${PROJECT_ID:?PROJECT_ID env var is required}"
REGION="${REGION:-us-central1}"
REPO="${REPO:-kmsfl}"
BACKEND_SERVICE="${BACKEND_SERVICE:-ff-backend}"
FRONTEND_SERVICE="${FRONTEND_SERVICE:-ff-frontend}"
GEMINI_MODEL="${GEMINI_MODEL:-gemini-helium}"
AR_HOST="${REGION}-docker.pkg.dev"
BACKEND_IMAGE="${AR_HOST}/${PROJECT_ID}/${REPO}/${BACKEND_SERVICE}:latest"
FRONTEND_IMAGE="${AR_HOST}/${PROJECT_ID}/${REPO}/${FRONTEND_SERVICE}:latest"
cd "$(dirname "$0")/.."

deploy_backend() {
    gcloud builds submit --project "$PROJECT_ID" --config deploy/cloudbuild.backend.yaml \
        --substitutions "_IMAGE=${BACKEND_IMAGE}" .
    gcloud run deploy "$BACKEND_SERVICE" --project "$PROJECT_ID" --region "$REGION" \
        --image "$BACKEND_IMAGE" --platform managed --no-allow-unauthenticated \
        --ingress all --execution-environment gen2 --memory 512Mi --cpu 1 \
        --concurrency 40 --min-instances 0 --max-instances 3 --timeout 300 \
        --update-env-vars "ALLOWED_ORIGINS=,GEMINI_MODEL=${GEMINI_MODEL}" \
        --remove-env-vars LLM_BASE_URL,LLM_AUDIENCE,LLM_USAGE_FILE,LLM_MONTHLY_BUDGET_SECONDS \
        --set-secrets GEMINI_API_KEY=gemini-api-key:latest
}

deploy_frontend() {
    local backend_url
    gcloud builds submit --project "$PROJECT_ID" --config deploy/cloudbuild.frontend.yaml \
        --substitutions "_IMAGE=${FRONTEND_IMAGE}" .
    backend_url="$(gcloud run services describe "$BACKEND_SERVICE" --project "$PROJECT_ID" \
        --region "$REGION" --format='value(status.url)')"
    gcloud run deploy "$FRONTEND_SERVICE" --project "$PROJECT_ID" --region "$REGION" \
        --image "$FRONTEND_IMAGE" --platform managed --allow-unauthenticated \
        --ingress all --memory 512Mi --cpu 1 --concurrency 80 --min-instances 0 \
        --max-instances 3 --timeout 300 \
        --set-env-vars "BACKEND_URL=${backend_url},BACKEND_AUDIENCE=${backend_url}" \
        --set-secrets SITE_PASSWORD=site-password:latest
    gcloud run services describe "$FRONTEND_SERVICE" --project "$PROJECT_ID" \
        --region "$REGION" --format='value(status.url)'
}

case "${1:-all}" in
    backend) deploy_backend ;;
    frontend) deploy_frontend ;;
    all) deploy_backend; deploy_frontend ;;
    *) echo "Usage: $0 [backend|frontend|all]" >&2; exit 2 ;;
esac
