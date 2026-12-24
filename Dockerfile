FROM --platform=$BUILDPLATFORM node:26-slim AS web
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
COPY server server
COPY web web
RUN npx vite build web --logLevel warn && npm prune --ignore-scripts --omit=dev

FROM node:26-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.12.21 /uv /usr/local/bin/uv
WORKDIR /app
ENV NODE_ENV=production HOST=0.0.0.0 PORT=8080 UV_PYTHON_INSTALL_DIR=/opt/python UV_COMPILE_BYTECODE=1
COPY engine engine
RUN uv sync --project engine --locked --no-dev --no-cache
COPY --from=web /app/node_modules node_modules
COPY --from=web /app/package.json ./
COPY --from=web /app/server server
COPY --from=web /app/web/dist web/dist
RUN mkdir -p var/data && chown -R node var
USER node
EXPOSE 8080
CMD ["node", "server/main.ts"]
