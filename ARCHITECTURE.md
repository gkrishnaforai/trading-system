# Architecture — read tier / worker tier / job stream

Canonical reference for how request, compute, and job traffic flows.
The rule set in AGENTS.md derives from this document — when a new
endpoint, job, or service is added, it must fit one of the lanes
below or this document gets updated, not bypassed.

## Lanes

```
browser ──▶ Traefik (Coolify) ──▶ frontend :3000 (Next.js SSR)
                                       │
            reads (server-side fetch)  ├─▶ go-api :8000   (compiled read tier)
            compute calls              └─▶ python-worker :8001 (analysis surface)

scheduler ──tick──▶ XADD ts:jobs ──▶ python-worker-job-worker × N
                                      └─ executes via shared dispatch
Redis :6379 ── streams (ts:jobs, ts:jobs:dlq) + job locks/state
Postgres ── system of record (job_runs, ledgers, app data) via pgbouncer
```

## Ownership rules (Phase A — convention)

| Surface | Owner | Notes |
|---|---|---|
| UI data reads (JSON over Postgres) | go-api | compiled, low-overhead; new read endpoints go here |
| Writes that trigger work | go-api + python | producer XADDs to `ts:jobs`, returns immediately |
| Analysis / ML / LangGraph / loaders | python-worker | FastAPI compute surface + job executors |
| Job execution | job-worker replicas | consumer group on `ts:jobs` |
| Scheduling / dependency graph | scheduler | thin producer — decides *when*, never *how* |

`python-worker` remains both the analysis API and the executor
runtime today; the convention is that **new read endpoints go to
go-api**, new compute to Python, and nothing new enqueues work except
through `app/workers/job_producer.py` (the single stream seam).

## Job stream contract (ts:jobs)

Field contract shared by the Python producer, the Go
`RedisStreamJobQueue`, and the stream worker:

```
job_id       uuid                  (dedupe/audit key)
job_type     string                dispatch key — registry below
payload      json                  job-type-specific
enqueued_at  iso-8601 utc
```

| job_type | payload | executor |
|---|---|---|
| `scheduled_job` | `{name, claim}` | `_run_job(name)` — the JOBS registry in board_api; `claim` is the lock token |
| `fair_value_warmup` | `{symbol, force}` | FV resolver warmup on writes |
| `portfolio_data_load` / `portfolio_analysis` / `portfolio_rebalance` / `trading_decision_v3` | varies | worker's data-load pipelines |

Consumer group `python-workers`; `XAUTOCLAIM` reclaims crashed
consumers; failures route to `ts:jobs:dlq`.

## Execution model (Phase B)

One fire seam — `dispatch_named_job(name)`:

1. `acquire_job_lock(name)` — `SET ts:joblock:<name> <token> NX EX`
   (ttl = job timeout + grace). Distributed dedupe: works whether the
   fire came from the scheduler tick, a manual kick, or a second
   replica. `None` → `already_running`.
2. If the stream has live consumers → `XADD scheduled_job{name,claim}`
   → `queued`. If enqueue fails or no consumers attached → run
   `_run_job` in-process → `started`. Either way the lock is released
   when execution ends (worker releases on stream path; dispatcher on
   local path).
3. `_mark` is the single state seam: in-memory `_jobs` + Redis hash
   `ts:jobstate` (cluster-visible running state) + `job_runs` ledger
   row on completion. Status endpoints merge `ts:jobstate` so running
   jobs show correctly regardless of which process executes them.

Deliberately **local** (never stream-routed): `_run_all` and
`recompute-sheet` — sequential chains whose stages read each other's
just-written output; scattering across workers would break the
intra-run data deps.

The dependency graph (`depends_on`, catch-up, priority, per-tick cap)
stays producer-side in the scheduler — don't enqueue what shouldn't
run yet. `XPENDING` lag is the scale signal.

## Scaling (Phase C)

- Workers are stateless — `docker compose --scale
  python-worker-job-worker=N` (or Coolify replicas) adds consumers;
  the group splits the stream automatically.
- `/admin` shows live worker count, per-consumer pending/idle, stream
  length, and DLQ depth via go-api
  `GET /api/v1/admin/job-queue/status` — the first go-api read the UI
  consumes, the reference pattern for the read tier.
- On-demand scaling (later): scale on `XPENDING`/`Lag` — the metric
  already exists, automation comes after manual scaling is exercised.

## Why Redis Streams (not Kafka/Celery)

Matches the workload: at-least-once consumer groups, PEL +
XAUTOCLAIM crash reclaim, DLQ, and ops already deployed — without a
broker's operational surface. Kafka earns its keep at sustained
high-rate fan-out; this system's bottleneck is provider rate limits
and LLM latency, not message throughput.

## Deployment surface

- Only `frontend:3000` publishes publicly; internal services bind
  `127.0.0.1` or stay network-internal (see AGENTS.md).
- `python-worker-job-worker` lives under the `workers` compose
  profile — when enabled, scheduled jobs execute on the stream;
  without it, `dispatch_named_job` falls back to in-process so a
  worker-less deployment still runs correctly.
- Postgres backups: `backup` service → `postgres_backups` volume
  (nightly `pg_dump -Fc`, `BACKUP_CRON`/`BACKUP_KEEP_DAYS`).

## AI quarterly summary (planned — input contract)

The future `ai-quarter-brief` job summarizes one (symbol, quarter)
per LLM call. Its input is a single assembled packet, and the
contract is documented now so the flag ships against it unchanged:

```
company_health_quarterly (journal row: score, drivers,
  red_flags, filing_accn)              ──┐
income/balance/cash_flow/ratios         │
  (data_source='sec_edgar' rows)        │ input_packet()
fact_observations (EarningsPerShare*,   ├─ app/signals/
  DividendsPerShare*, 75-105d spans)    │  quarterly_brief.py
driver_commitments + driver:*           │
  thesis_watches (open + scored)        │
edgar_filings (10-Q/10-K + 8-K window) ──┘
        │
        ▼  packet (qb_v1): identity · health · reported ·
           guidance · dividend · filings · evidence_ids ·
           grounding{rules, output_schema}
        │
llm_completion ──▶ grounded output ──▶ postcheck (every output
                                      number must exist verbatim
                                      in the packet) ──▶ brief row
```

Design rules (mirrors the citation-grounded benchmarks):

- **Input is structured rows only** — resolved statements, the
  versioned journal, verbatim commitments. No transcripts, no free
  prose for the model to paraphrase into numbers it invents.
- **Every figure carries `evidence`** — accession or packet path.
  Output cites IDs; "ghost citations" are the classic failure.
- **reported ≠ guidance** — separate packet sections so a printed
  quarter can never read as forward outlook.
- **Quote-or-null** — missing input is a fact (named in `gaps`),
  never a blank to fill.
- **Postcheck is code, not prompt** — the job drops output claims
  whose numbers aren't verbatim in the packet; it never "fixes".
- Flag: `AI_QUARTER_BRIEF` env + `ai-quarter-brief` JOBS entry.
  `coverage: no_dossier` → skip. LLM calls go through
  `llm_completion` like everything else.

## SEC-primary financials (public-data spine)

Reported financials are moving from provider APIs to SEC XBRL as the
primary source, verified in dual-run before cutover:

- `edgar_facts` (A2) — `companyfacts` → `fact_observations`, verbatim
  with vintage (`filed_at`), dedup-hashed; restatements arrive as new
  observations. Horizon ~3.3y (`MP_EDGAR_FACTS_DAYS`).
- `edgar_resolver` (A4) — observations → canonical
  `income_statements`/`balance_sheets`/`cash_flow_statements`/
  `financial_ratios` with `data_source='sec_edgar'`, ~9 quarters
  (`MP_EDGAR_QUARTERS`). Tag-preference chains per concept;
  standalone quarters resolve directly, then validated derivation:
  Q4 = FY − 9M-YTD (Rule A2) or YTDₙ − YTDₙ₋₁ (Rule B) for flow
  units only — `shares` unit is never differenced (period averages
  aren't subtractive). Derived facts land as `is_derived` rows citing
  parents. Period ends require a fiscal-span duration fact —
  event-date instants can't crowd the quarter window.
- `fundamental_journal` — FMP statements → `fundamental_quarterly`
  (the provider-side journal; filingDate is the knowledge key).
- `sec-fmp-parity` validator — every shared
  (symbol, period_end, field) diffs SEC-resolved vs FMP journal under
  per-field tolerances (EPS gets an absolute floor, capex compares
  magnitudes). Divergences, unresolved SEC fields, and journal gaps
  all ledger as findings — the report is the cutover-readiness gate.
  Live harness: `MP_SEC_VERIFY=1 pytest tests/test_sec_fmp_parity_live.py`.
- `fundamentals_source` (P3) — read seam returning FMP-shaped dicts
  from SEC canonical rows, so flywheel legs (`_fundamental_accel`,
  `_balance_health`) consume either source with zero math changes.
  `MP_FUNDAMENTALS_SOURCE=sec|fmp|dual` — dual is SEC-first with FMP
  null-fill; `MP_DATA_MODE=public_only` forces sec. Metrics TTM legs
  (EBITDA ≈ OI+D&A over last 4 quarters) and balance fields
  (buybacks, dividends, leases, NCI, derived total_debt) extract from
  migrations 270-272 columns.
- Provider-convention fields (verified against FMP journal):
  `totalDebt = longTermDebt(NC) + shortTermDebt(current maturities +
  CP + borrowings + bank repo legs) + capitalLeaseObligations
  (finance + operating leases)`. Banks resolve gross revenue
  (`InterestIncomeOperating + NoninterestIncome`, both legs required)
  — JPM total_revenue and total_debt match FMP to the dollar.
  Residual documented gaps: GOOGL total_debt +6~24% (FMP maps only
  the presented noncurrent lease line; SEC carries the full
  footnote-tagged stack — the SEC figure is more complete), AAPL
  FY26 (+15% — FMP reported capitalLeaseObligations=0 on a 10-K that
  does file lease facts; SEC is correct), and bank `sec_missing`
  fields (gross_profit/inventory are not bank concepts).
- Known scope limits: consensus/estimates and non-GAAP figures are
  not filed data (FMP or another source stays); issuers
  with no `GrossProfit` tag (GOOGL) report `sec_missing`, not a
  synthesized value; annual-only tags (FY-end share averages) are
  `sec_missing` intra-year — dual-mode FMP fill covers them until P4.
