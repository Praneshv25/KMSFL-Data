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
#   ./deploy/deploy.sh                # builds + deploys all three services
#   ./deploy/deploy.sh backend        # only redeploy backend
#   ./deploy/deploy.sh frontend       # only redeploy frontend
#   ./deploy/deploy.sh llm            # only redeploy the Ask Madden model server
#   ./deploy/deploy.sh model          # one-time: copy the model file into Cloud Storage
#
# First deploy of Ask Madden's self-hosted model: run `model` once, then `all`.
#
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?PROJECT_ID env var is required}"
REGION="${REGION:-us-central1}"
REPO="${REPO:-kmsfl}"
BACKEND_SERVICE="${BACKEND_SERVICE:-ff-backend}"
FRONTEND_SERVICE="${FRONTEND_SERVICE:-ff-frontend}"
LLM_SERVICE="${LLM_SERVICE:-ff-llm}"

# Ask Madden model. Any chat GGUF on Hugging Face works; to switch, change
# these two, then run `./deploy/deploy.sh model` and `./deploy/deploy.sh llm`.
# Keep the file under 5 GB (the Cloud Storage free tier).
MODEL_REPO="${MODEL_REPO:-unsloth/Qwen3.5-4B-GGUF}"
MODEL_FILE="${MODEL_FILE:-Qwen3.5-4B-Q4_K_M.gguf}"

# Bucket holding the model file and the monthly usage meter. Must be in
# us-central1, us-east1 or us-west1 to count against the free 5 GB.
LLM_BUCKET="${LLM_BUCKET:-${PROJECT_ID}-ask-madden}"

# Free-tier guard: seconds per month the backend may spend waiting on ff-llm.
# While a question is being answered three instances are billing: ff-llm
# (4 vCPU) plus the backend and frontend that are waiting on it (1 vCPU each),
# so each second costs 6 vCPU-seconds. The free tier is 180,000 vCPU-seconds a
# month across the whole billing account, so 30,000 s would use all of it.
# 18,000 s uses 60% and leaves the rest for normal page views and for anything
# else on the same billing account. Lower it if that account runs other
# Cloud Run services.
LLM_MONTHLY_BUDGET_SECONDS="${LLM_MONTHLY_BUDGET_SECONDS:-18000}"

# Largest model file `deploy.sh model` will upload. Cloud Storage keeps 5 GB
# free; this leaves room for the usage meter and a margin.
MAX_MODEL_BYTES=4500000000

AR_HOST="${REGION}-docker.pkg.dev"
BACKEND_IMAGE="${AR_HOST}/${PROJECT_ID}/${REPO}/${BACKEND_SERVICE}:latest"
FRONTEND_IMAGE="${AR_HOST}/${PROJECT_ID}/${REPO}/${FRONTEND_SERVICE}:latest"
LLM_IMAGE="${AR_HOST}/${PROJECT_ID}/${REPO}/${LLM_SERVICE}:latest"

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

upload_model() {
    local model_url="https://huggingface.co/${MODEL_REPO}/resolve/main/${MODEL_FILE}"

    # Free-tier checks before anything is created.
    case "${REGION}" in
        us-central1|us-east1|us-west1) ;;
        *)
            echo "ERROR: Cloud Storage is only free in us-central1, us-east1 and us-west1 (REGION=${REGION})." >&2
            exit 1
            ;;
    esac
    local model_bytes
    model_bytes="$(curl --silent --head --location "${model_url}" \
        | tr -d '\r' | awk 'tolower($1) == "content-length:" { n = $2 } END { print n + 0 }')"
    if (( model_bytes == 0 )); then
        echo "ERROR: could not read the size of ${model_url}." >&2
        exit 1
    fi
    if (( model_bytes > MAX_MODEL_BYTES )); then
        echo "ERROR: ${MODEL_FILE} is ${model_bytes} bytes; over the ${MAX_MODEL_BYTES}-byte limit that keeps the bucket inside the 5 GB free tier." >&2
        exit 1
    fi

    echo "=== Creating bucket gs://${LLM_BUCKET} (if needed) ==="
    if ! gcloud storage buckets describe "gs://${LLM_BUCKET}" \
            --project "${PROJECT_ID}" >/dev/null 2>&1; then
        gcloud storage buckets create "gs://${LLM_BUCKET}" \
            --project "${PROJECT_ID}" \
            --location "${REGION}" \
            --uniform-bucket-level-access
    fi

    echo "=== Copying ${MODEL_REPO}/${MODEL_FILE} into the bucket ==="
    gcloud builds submit \
        --project "${PROJECT_ID}" \
        --config deploy/cloudbuild.model.yaml \
        --no-source \
        --substitutions "_MODEL_URL=${model_url},_BUCKET=${LLM_BUCKET},_MODEL_FILE=${MODEL_FILE}"

    echo "=== Bucket contents (keep the total under 5 GB; delete old models) ==="
    gcloud storage ls --long "gs://${LLM_BUCKET}"
}

build_and_push_llm() {
    echo "=== Building model server image ==="
    gcloud builds submit \
        --project "${PROJECT_ID}" \
        --config deploy/cloudbuild.llm.yaml \
        --substitutions "_IMAGE=${LLM_IMAGE}" \
        .
}

deploy_llm() {
    echo "=== Deploying model server to Cloud Run (private) ==="
    # --max-instances 1 caps the worst case at one 4-vCPU instance.
    # --min-instances 0 and --cpu-throttling keep it on request-based billing:
    # nothing is charged while no question is being answered.
    # The HTTP startup probe keeps the instance in "starting" (CPU allocated)
    # until the model has finished loading; llama-server answers 503 before.
    gcloud run deploy "${LLM_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --image "${LLM_IMAGE}" \
        --platform managed \
        --no-allow-unauthenticated \
        --ingress all \
        --execution-environment gen2 \
        --port 8080 \
        --memory 8Gi \
        --cpu 4 \
        --concurrency 4 \
        --min-instances 0 \
        --max-instances 1 \
        --cpu-throttling \
        --timeout 300 \
        --startup-probe "httpGet.path=/health,httpGet.port=8080,periodSeconds=5,timeoutSeconds=3,failureThreshold=48" \
        --add-volume "name=models,type=cloud-storage,bucket=${LLM_BUCKET},readonly=true" \
        --add-volume-mount "volume=models,mount-path=/models" \
        --set-env-vars "LLAMA_ARG_MODEL=/models/${MODEL_FILE}"
}

deploy_backend() {
    echo "=== Reading model server URL ==="
    local llm_url
    llm_url="$(gcloud run services describe "${LLM_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --format='value(status.url)' 2>/dev/null || true)"
    if [[ -z "${llm_url}" ]]; then
        echo "ERROR: could not read ${LLM_SERVICE} URL. Run './deploy/deploy.sh model' once, then './deploy/deploy.sh llm'." >&2
        exit 1
    fi
    echo "Model server is at: ${llm_url}"

    echo "=== Deploying backend to Cloud Run (private) ==="
    # The bucket mount holds the monthly usage meter (LLM_USAGE_FILE), so the
    # count survives scale-to-zero. 300 s timeout: a CPU model is slow.
    gcloud run deploy "${BACKEND_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --image "${BACKEND_IMAGE}" \
        --platform managed \
        --no-allow-unauthenticated \
        --ingress all \
        --execution-environment gen2 \
        --memory 512Mi \
        --cpu 1 \
        --concurrency 40 \
        --min-instances 0 \
        --max-instances 3 \
        --timeout 300 \
        --add-volume "name=llm-state,type=cloud-storage,bucket=${LLM_BUCKET}" \
        --add-volume-mount "volume=llm-state,mount-path=/mnt/llm" \
        --remove-secrets "GEMINI_API_KEY" \
        --set-env-vars "ALLOWED_ORIGINS=,LLM_BASE_URL=${llm_url},LLM_AUDIENCE=${llm_url},LLM_USAGE_FILE=/mnt/llm/ask-madden-usage.json,LLM_MONTHLY_BUDGET_SECONDS=${LLM_MONTHLY_BUDGET_SECONDS}"

    echo "=== Allowing the backend to call the model server ==="
    local backend_sa
    backend_sa="$(gcloud run services describe "${BACKEND_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --format='value(spec.template.spec.serviceAccountName)')"
    if [[ -z "${backend_sa}" ]]; then
        # No explicit service account: Cloud Run uses the default Compute SA.
        backend_sa="$(gcloud projects describe "${PROJECT_ID}" \
            --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
    fi
    gcloud run services add-iam-policy-binding "${LLM_SERVICE}" \
        --project "${PROJECT_ID}" \
        --region "${REGION}" \
        --member "serviceAccount:${backend_sa}" \
        --role "roles/run.invoker" >/dev/null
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
        --timeout 300 \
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
    model)
        upload_model
        ;;
    llm)
        build_and_push_llm
        deploy_llm
        ;;
    all)
        build_and_push_llm
        deploy_llm
        build_and_push_backend
        deploy_backend
        build_and_push_frontend
        deploy_frontend
        ;;
    *)
        echo "Unknown target: ${target} (expected 'backend', 'frontend', 'llm', 'model', or 'all')" >&2
        exit 2
        ;;
esac
