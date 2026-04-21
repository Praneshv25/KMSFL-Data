# syntax=docker/dockerfile:1.7

# ---------- Build stage ----------
FROM node:20-alpine AS build

WORKDIR /app

# Install deps first for better layer caching.
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci

# Build the SvelteKit app (adapter-node emits /app/build).
COPY frontend/ ./
RUN npm run build

# Drop dev dependencies from node_modules to shrink runtime image.
RUN npm prune --omit=dev

# ---------- Runtime stage ----------
FROM node:20-alpine AS runtime

ENV NODE_ENV=production \
    PORT=8080

WORKDIR /app

# Copy the built server + the pruned production node_modules.
COPY --from=build /app/build /app/build
COPY --from=build /app/node_modules /app/node_modules
COPY --from=build /app/package.json /app/package.json

# adapter-node respects HOST and PORT env vars.
ENV HOST=0.0.0.0
EXPOSE 8080

# Non-root runtime.
RUN addgroup -g 10001 app && adduser -S -u 10001 -G app app \
 && chown -R app:app /app
USER app

CMD ["node", "build"]
