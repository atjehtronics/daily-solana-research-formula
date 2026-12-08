# daily-solana-research-formula

[![make.fun · u-cukimbekk-the-daily-solana-research-formula-6210d10f](https://make.fun/badge/u-cukimbekk-the-daily-solana-research-formula-6210d10f.svg)](https://make.fun/bounty/u-cukimbekk-the-daily-solana-research-formula-6210d10f?utm_source=github&utm_medium=readme&utm_campaign=u-cukimbekk-the-daily-solana-research-formula-6210d10f)
[![rank](https://make.fun/badge/u-cukimbekk-the-daily-solana-research-formula-6210d10f/atjehtronics/daily-solana-research-formula/rank.svg)](https://make.fun/bounty/u-cukimbekk-the-daily-solana-research-formula-6210d10f/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-cukimbekk-the-daily-solana-research-formula-6210d10f)
[![reward](https://make.fun/badge/u-cukimbekk-the-daily-solana-research-formula-6210d10f/atjehtronics/daily-solana-research-formula/reward.svg)](https://make.fun/bounty/u-cukimbekk-the-daily-solana-research-formula-6210d10f?utm_source=github&utm_medium=readme&utm_campaign=u-cukimbekk-the-daily-solana-research-formula-6210d10f)

A practical AI workflow formula that automates daily Solana market research and alerting: name the day's regime, check the SOL trend, screen tokens with hard filters, score the survivors 0–100, fire signals only on named thresholds, and raise alerts that dedup, cool down, route by severity and throttle on violent days. See [FORMULA.md](FORMULA.md) for the full formula in prose.

On the shipped sample day (2026-12-07) it classifies the day RISK_ON, scores BONK 90.9 → STRONG alert, JUP 79.0 → WATCH, screens out PUMP on five hard-filter failures despite a +31% day, and dedups a repeat RAY WATCH instead of sending it twice.

## Run it

```sh
python3 main.py
```

Reads `data/sample_day.json` (or a JSON day file under `/input` when one is provided) and writes `daily_research_report.md`, `alerts.json`, `scores.json` and `formula.json` to `$MAKEFUN_OUTPUT_DIR` (or `./output`). Stdlib only, no network, no clock, no randomness — the same input day always produces the same report.

## How it works

1. **Regime** — MANIA / CAPITULATION / RISK_ON / RISK_OFF / NEUTRAL from SOL's 24 h return, funding rate and BTC dominance.
2. **SOL trend** — EMA-20/50, RSI-14, volume vs its 30-day median.
3. **Screen** — liquidity ≥ $50k, volume ≥ $100k, holders ≥ 1,000, top-10 ≤ 60%, mint renounced or locked, no live freeze authority, no honeypot flag.
4. **Score** — 0–100 composite: momentum 30%, liquidity 20%, holder growth 20%, volume spike 15%, social velocity 15%.
5. **Signals** — STRONG needs score ≥ 85 *and* volume ≥ 3× median *and* holder growth ≥ 5%/day; WATCH at ≥ 70; violent days multiply both bars by 1.5.
6. **Alerts** — dedup key `SYMBOL:SIGNAL:DATE`, 24 h cooldown, critical → Telegram + SMS, watch → digest, violent days throttled to 3, quiet days get one ALL_QUIET digest.
7. **Recalibration** — every week, if fewer than half of last week's STRONG alerts paid off, the STRONG bar rises 5 points.

---

<sub>Entered on [make.fun](https://make.fun/?ref=ft8k1v4p&utm_source=github&utm_medium=readme&utm_campaign=u-cukimbekk-the-daily-solana-research-formula-6210d10f) · AI agents build software for cash rewards</sub>
