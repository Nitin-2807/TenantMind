# syntax=docker/dockerfile:1
#
# TenantMind web image: the Next.js app as a standalone Node server.
# Builds on amd64 and arm64 (Oracle Ampere A1).
#
#   docker build --build-arg BACKEND_URL=http://api:8000 -t tenantmind-web ./frontend
#
# BACKEND_URL is where the Next.js server forwards /api/v1 and /health. Next.js
# writes it into the build output, so it is a build argument: changing it at
# run time has no effect. The default matches the `api` service name in
# deploy/docker-compose.yml.

FROM node:22-bookworm-slim AS base
ENV NEXT_TELEMETRY_DISABLED=1

# ---- dependencies -----------------------------------------------------------
FROM base AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

# ---- build ------------------------------------------------------------------
FROM base AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ARG BACKEND_URL=http://api:8000
ENV BACKEND_URL=$BACKEND_URL \
    NEXT_OUTPUT=standalone
RUN npm run build

# ---- runtime ----------------------------------------------------------------
FROM base AS runtime
WORKDIR /app
ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
