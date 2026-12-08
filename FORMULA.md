# The Daily Solana Research Formula

A practical AI workflow formula that automates one day of Solana market
research and alerting. It runs once a day at 06:00 UTC, takes about fifteen
minutes, and ends with a report a human can act on in two minutes. The
runnable version is `main.py` (stdlib-only Python, no network, fully
deterministic); this document is the same formula in prose, so a reviewer
can judge the thinking without running the code.

## 0. What it reads (named sources)

| Input | Source | Why this one |
|---|---|---|
| SOL + token prices, 24 h volume | CoinGecko API, Binance klines | Two price feeds, so one outage never blinds the run |
| Pairs, liquidity, volume spikes | DexScreener | The fastest public pair feed on Solana |
| Holders, mint/freeze authority, new pairs | Helius RPC, Solscan | On-chain truth about who can still mint or freeze |
| Funding rate, open interest | Coinglass | Crowded positioning is the earliest warning |
| BTC dominance | CoinGecko global | SOL rarely moves alone; dominance says which way |
| Sentiment velocity | X search, Telegram channel counts | Mentions per day, counted, never vibes |
| Macro calendar | ForexFactory / CoinDesk calendar | FOMC and CPI days change every threshold below |

The shipped `data/sample_day.json` stands in for those feeds so the
routine is runnable and checkable offline. In live use the ingest step
writes one day file in exactly that schema, and the program reads it from
`/input` when one is handed to it.

## 1. Name the day first (regime)

Before any token is judged, classify the day from SOL's 24 h return,
funding and BTC dominance:

- **MANIA** — SOL +8% or more in 24 h *and* funding at or above +0.08%
  per 8 h. Crowded longs; the bar for every alert rises.
- **CAPITULATION** — SOL −8% or more *and* funding at or below −0.05%.
  Panic; same raised bar, and no new longs are alerted at all.
- **RISK_ON** — SOL +2% or more. Normal bullish day.
- **RISK_OFF** — SOL −2% or less. Normal bearish day.
- **NEUTRAL** — inside the ±2% band.

On a violent day (MANIA or CAPITULATION) every signal threshold is
multiplied by 1.5 and at most 3 alerts go out. On a NEUTRAL day where no
token scores 60, the run sends exactly one digest — "all quiet" — and
nothing else. The loop survives a quiet Sunday as well as a violent one
because the quiet and violent paths are written down, not improvised.

## 2. The SOL trend check

EMA-20 vs EMA-50 on hourly closes, RSI-14, and 24 h volume against its
30-day median:

- EMA-20 above EMA-50 with RSI below 70 → **UPTREND**.
- EMA-20 below EMA-50 with RSI above 30 → **DOWNTREND**.
- Anything else → **RANGE**.
- RSI at or above 70 is overbought, at or below 30 oversold — noted in
  the report, never a trade signal on its own.

## 3. Hard filters (screening)

A token that fails any one of these is out, whatever its hype:

- Liquidity at least $50,000 — below this it cannot be traded.
- 24 h volume at least $100,000 — below this a move is noise.
- At least 1,000 holders — thinner distribution is too easy to move.
- Top-10 holders at most 60% — above this one wallet can dump it.
- Mint authority renounced *or* locked — a live unlocked mint can
  inflate supply at will.
- Freeze authority not live.
- No honeypot flag.

The sample day's PUMP token fails five of these at once (thin liquidity,
640 holders, 74% top-10 concentration, live mint and freeze authority)
and is screened out despite a +31% day — exactly the trap this stage
exists to catch.

## 4. Scoring (0–100, bounded legs)

Every surviving token gets one composite score. Each leg is clamped to
0–100 so no single hype metric can carry a token:

| Leg | Weight | What it measures |
|---|---|---|
| Momentum | 30% | 24 h return vs the watchlist median |
| Liquidity | 20% | log of liquidity — depth, not size alone |
| Holder growth | 20% | holders growing per day |
| Volume spike | 15% | volume vs its 30-day median |
| Social velocity | 15% | mentions in the last 24 h |

## 5. Signals (named thresholds)

- **STRONG** — score ≥ 85 *and* volume ≥ 3× its median *and* holder
  growth ≥ 5%/day. All three together; one hot metric alone never
  alerts. Routed to Telegram + SMS.
- **WATCH** — score ≥ 70. Routed to the daily digest.
- **NOISE** — below 70. Logged in the report, never alerted.

On a violent day the 85 and 70 bars are multiplied by 1.5 (127.5 and
105 — effectively unreachable for STRONG, and WATCH needs an
exceptional day). That is deliberate: on a violent day the formula
would rather stay silent than chase the crowd.

## 6. Alerts (dedup, cooldown, routing)

- Every alert carries a dedup key: `SYMBOL:SIGNAL:DATE`. The same
  signal for the same token is never sent twice within 24 hours; the
  repeat is logged as deduped, not re-sent. The sample day shows this:
  RAY already raised a WATCH earlier in the day, so this run suppresses
  it and says so.
- Severity decides the route: critical (STRONG) → Telegram + SMS;
  watch → daily digest; info (ALL_QUIET) → digest only.
- Violent days throttle to the top 3 alerts by score; the rest are
  held for tomorrow's run and listed as throttled.
- Quiet days send one ALL_QUIET digest and nothing else.

## 7. The weekly loop (recalibration)

Every STRONG alert's 7-day outcome is logged. Once a week the formula
recalibrates itself: if fewer than half of last week's STRONG alerts
paid off, the STRONG bar rises by 5 points next week. If they mostly
paid off, the thresholds hold. A formula that never checks its own
record is a superstition; this one keeps score on itself.

## 8. What the run writes

- `daily_research_report.md` — the human-readable report.
- `alerts.json` — alerts, deduped items and throttled items, with dedup
  keys and routes.
- `scores.json` — every token's score, legs, signal and the screened-out
  list with reasons.
- `formula.json` — the formula itself as data: stages, filters, weights
  and thresholds, so the routine can be audited or re-run elsewhere.

## Run it

```sh
python3 main.py
```

Reads `data/sample_day.json` (or a JSON day file under `/input` when one
is provided) and writes the four files above to `$MAKEFUN_OUTPUT_DIR`
(or `./output`). No network, no clock, no randomness: the same input day
always produces the same report.
