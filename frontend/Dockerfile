FROM node:18-alpine AS builder

WORKDIR /app

COPY frontend/package*.json ./
RUN npm ci --include=dev

COPY frontend/ ./
RUN mkdir -p public
# NODE_OPTIONS caps V8 heap — an uncapped default (~4GB) gets the
# process OOM-killed on small build hosts (silent exit 1 in the log)
RUN NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 \
    NODE_OPTIONS=--max-old-space-size=2048 \
    npm run build

FROM node:18-alpine AS runner

WORKDIR /app

ENV NODE_ENV=production

COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static

EXPOSE 3000

CMD ["node", "server.js"]
