# syntax=docker/dockerfile:1
#
# builder-sandbox: stateless HTTP service implementing docs/api/11-internal-sandbox.md
# (offline Vite build + headless Chromium verification).
#
# Stages:
#   deps    - install the only runtime dependency (playwright-core, pinned)
#   warm    - online step: populate the offline npm cache for every Vite profile
#             under profiles/ (React: react, react-dom, vite, @vitejs/plugin-react,
#             typescript, @types/*, tailwindcss, @tailwindcss/vite, postcss,
#             autoprefixer, lucide-react, clsx; Vue: vue, @vitejs/plugin-vue, vite,
#             typescript, vue-tsc, @types/node) plus transitive deps
#   runtime - non-root service image with Chromium headless shell + warm cache
#
# Runtime has no database, no secrets, no business env, and needs no egress
# (see README.md §NetworkPolicy). EXPOSE is internal-only: do not publish.

FROM node:24-bookworm-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund \
    && npm cache clean --force

FROM node:24-bookworm-slim AS warm
WORKDIR /app
COPY lib ./lib
COPY profiles ./profiles
COPY scripts/warm-cache.mjs ./scripts/warm-cache.mjs
COPY fixtures/warm ./fixtures/warm
ENV SANDBOX_NPM_CACHE=/opt/npm-cache \
    SANDBOX_TMP_ROOT=/tmp/warm-build
RUN node scripts/warm-cache.mjs \
    && rm -rf /tmp/warm-build

FROM node:24-bookworm-slim AS runtime
WORKDIR /app
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    NODE_ENV=production \
    PORT=8080 \
    SANDBOX_HOST=0.0.0.0 \
    SANDBOX_NPM_CACHE=/opt/npm-cache \
    SANDBOX_TMP_ROOT=/tmp/build \
    TMPDIR=/tmp/build \
    LANG=C.UTF-8
COPY --from=deps /app/node_modules ./node_modules
# TMPDIR points at /tmp/build; it must exist before Playwright mkdtemps there.
RUN mkdir -p /tmp/build \
    && DEBIAN_FRONTEND=noninteractive \
        node node_modules/playwright-core/cli.js install --with-deps --no-progress chromium-headless-shell \
    && rm -rf /var/lib/apt/lists/* /root/.npm /tmp/* /ms-playwright/ffmpeg-* \
    && chmod -R a+rX /ms-playwright
COPY --from=warm /opt/npm-cache /opt/npm-cache
COPY package.json package-lock.json ./
COPY lib ./lib
COPY profiles ./profiles
COPY scripts ./scripts
COPY fixtures ./fixtures
RUN groupadd --system --gid 10001 sandbox \
    && useradd --system --uid 10001 --gid sandbox --home-dir /tmp/build --shell /usr/sbin/nologin sandbox \
    && mkdir -p /tmp/build \
    && chown -R sandbox:sandbox /tmp/build /opt/npm-cache \
    && chmod -R a+rX /app
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:'+(process.env.PORT||8080)+'/healthz').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "lib/server.js"]
