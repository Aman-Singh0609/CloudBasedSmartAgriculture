# syntax=docker/dockerfile:1.7
# AgricultureCloud web front end: the Vite build served by an unprivileged
# nginx, which also forwards /api and /health to the backend container.

ARG NODE_VERSION=22

# ---- build -------------------------------------------------------------------
FROM node:${NODE_VERSION}-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# ---- runtime -----------------------------------------------------------------
# Mainline is the branch nginx recommends for production; Dependabot keeps it current.
FROM nginxinc/nginx-unprivileged:1.31-alpine AS runtime

LABEL org.opencontainers.image.title="agricloud-web" \
      org.opencontainers.image.description="AgricultureCloud web front end (nginx)" \
      org.opencontainers.image.source="https://github.com/Aman-Singh0609/CloudBasedSmartAgriculture"

# Apply Alpine security updates published after the base image was built.
USER root
RUN apk upgrade --no-cache
USER 101

COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY nginx/security-headers.conf nginx/proxy-api.conf /etc/nginx/snippets/
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD ["wget", "-q", "--spider", "http://127.0.0.1:8080/healthz"]
