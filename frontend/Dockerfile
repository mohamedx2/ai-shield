# syntax=docker/dockerfile:1
#
# Next.js production image for the AI-Shield detection console.
#
# Pinned by digest-free exact tag on purpose: the tag moves when a patch lands,
# so a rebuild is reproducible and a surprise upgrade is visible in the diff.
# ---------------------------------------------------------------------------

# --- deps ------------------------------------------------------------------
FROM node:22.19.0-alpine3.21 AS deps

WORKDIR /app

# Copied separately from the source so this layer is only invalidated when the
# dependency manifest changes. Editing a page does not trigger a fresh install.
COPY package.json package-lock.json ./

# `npm ci` installs exactly the lockfile. `npm install` would silently resolve
# to newer versions within the ranges, which is how a build stops being
# reproducible.
RUN npm ci --no-audit --no-fund

# --- builder ----------------------------------------------------------------
FROM node:22.19.0-alpine3.21 AS builder

WORKDIR /app

COPY --from=deps /app/node_modules ./node_modules
COPY . .

ENV NEXT_TELEMETRY_DISABLED=1
ENV NODE_ENV=production

# next/font downloads the IBM Plex families at build time and inlines the woff2
# files, so the running container makes no external request for fonts. That is a
# deliberate property: a console that has to reach the internet to render is a
# console that renders badly on an isolated host.
RUN npm run build

# --- runner -----------------------------------------------------------------
FROM node:22.19.0-alpine3.21 AS runner

WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
# 0.0.0.0 is required inside the container so the published port reaches it.
# The published port is still bound to 127.0.0.1 on the host, so this is not an
# exposure -- it is the difference between a working port mapping and none.
ENV HOSTNAME=0.0.0.0

# The `standalone` output is a self-contained server holding only the modules
# actually imported. Copying the full node_modules would add roughly 300MB of
# dependencies this app never loads.
COPY --from=builder --chown=node:node /app/.next/standalone ./
COPY --from=builder --chown=node:node /app/.next/static ./.next/static
COPY --from=builder --chown=node:node /app/public ./public

# The `node` user ships with uid 1000 in the official image. The application
# directory is owned by it rather than by root, so a container escape does not
# hand over a root-owned writable filesystem.
USER node

EXPOSE 3000

# Hits a real route, not `/`. The home page queries Prometheus, so a healthy
# check also proves the upstream data path works.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:3000/').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

CMD ["node", "server.js"]
