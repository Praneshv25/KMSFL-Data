# Deployment architecture

The public Cloud Run frontend uses a shared password and proxies API requests to the private Cloud Run backend using a Google-signed identity token. The backend serves league data from a SQLite database baked into its image. For Ask Madden, it sends prompts to the Gemini Developer API using the `gemini-api-key` secret, validates the resulting SQL, and executes it against read-only database views. It sends a limited result sample to Gemini for a narrative summary.

Cloud Build builds the backend and frontend images and stores them in Artifact Registry. `deploy/deploy.sh` deploys them, with `GEMINI_MODEL` selecting the Gemini model. Both services scale to zero. Gemini API usage is billed separately and is not covered by the old self-hosted model's time-based usage meter.

The previous `ff-llm` service and model bucket may still exist in the project, but the Gemini backend does not call them. See [DEPLOY.md](DEPLOY.md) for deployment and verification steps.
