# Ask Madden's model server: llama.cpp serving an open-weights GGUF model on CPU.
#
# The model file is NOT in this image. It lives in a Cloud Storage bucket that
# Cloud Run mounts at /models (see deploy/deploy.sh), because Artifact Registry
# only stores 0.5 GB for free and Cloud Storage stores 5 GB for free.
FROM ghcr.io/ggml-org/llama.cpp:server

# Cloud Run sends requests to $PORT (8080). Which model to load is set at
# deploy time through LLAMA_ARG_MODEL.
ENV LLAMA_ARG_HOST=0.0.0.0 \
    LLAMA_ARG_PORT=8080

# --parallel 2      one slot (and prompt cache) for SQL, one for the summary
# --ctx-size 8192   shared by the two slots
# --threads 4       matches the 4 vCPUs the service is deployed with
# --no-mmap         read the model into RAM in one pass; page-faulting it in
#                   through the Cloud Storage mount is much slower
# --reasoning-budget 0   no hidden "thinking" tokens: they are slow on CPU
CMD ["--parallel", "2", "--ctx-size", "8192", "--threads", "4", \
     "--no-mmap", "--reasoning-budget", "0", "--no-webui"]
