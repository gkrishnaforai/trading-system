FROM node:18.20.8-bookworm-slim AS builder

WORKDIR /app

COPY frontend/package*.json ./
RUN npm ci --include=dev

COPY frontend/ ./
RUN mkdir -p public
# diagnostic: which native SWC binary did npm select (musl vs gnu)?
RUN node -p "process.version + ' / ' + process.platform + ' / ' + process.arch" \
    && npm ls @next/swc-linux-x64-musl @next/swc-linux-x64-gnu || true
# NODE_OPTIONS caps V8 heap — an uncapped default (~4GB) gets the
# process OOM-killed on small build hosts (silent exit 1 in the log)
# Failure path dumps the build log + sanitized env LAST so the real
# error lands in the tail of the step output (Coolify truncates the head).
RUN NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 \
    NODE_OPTIONS=--max-old-space-size=2048 \
    npm run build > /tmp/next-build.log 2>&1 || { \
      tail -100 /tmp/next-build.log; \
      echo '=== step env (sanitized) ==='; \
      env | sort | grep -vEi 'secret|token|pass|key|url|hash'; \
      tail -40 /root/.npm/_logs/*.log 2>/dev/null; \
      exit 1; \
    }

FROM node:18.20.8-bookworm-slim AS runner

WORKDIR /app

ENV NODE_ENV=production

COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static

EXPOSE 3000

CMD ["node", "server.js"]
