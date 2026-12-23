# syntax=docker/dockerfile:1

# Build the static site, then serve it with nginx, which also proxies /api to
# the backend so the browser only ever talks to one origin.

FROM node:24-slim AS build

RUN npm install --global pnpm@10.33.0
WORKDIR /app

# Dependencies first: this layer is rebuilt only when the lockfile changes.
COPY package.json pnpm-lock.yaml ./
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile

COPY . .
RUN pnpm build


# The unprivileged image runs nginx as a non-root user and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.30-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080
