-- request_perf_log — the durable slow-request ledger the timing
-- middleware writes. One row per request over the threshold, so the
-- admin page can answer 'where is the system slow' with aggregation
-- instead of docker-log scraping (which dies on every restart).
-- route = the FastAPI path template (/symbol/{sym}/technicals) —
-- that's the groupable key; path keeps the raw URL for detail.
CREATE TABLE IF NOT EXISTS request_perf_log (
    id          bigserial PRIMARY KEY,
    ts          timestamptz NOT NULL DEFAULT now(),
    method      text NOT NULL,
    path        text NOT NULL,
    route       text,
    ms          integer NOT NULL,
    status      integer
);
CREATE INDEX IF NOT EXISTS request_perf_log_ts_idx
    ON request_perf_log (ts DESC);
CREATE INDEX IF NOT EXISTS request_perf_log_route_ts_idx
    ON request_perf_log (route, ts DESC);
