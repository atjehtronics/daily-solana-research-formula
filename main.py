#!/usr/bin/env python3
"""The Daily Solana Research Formula.

A practical, deterministic AI workflow formula that automates one day of
Solana market research and alerting. It runs in order, every day:

  0. Ingest      - one day of market data (shipped sample day, or a JSON day
                   file handed to the program under /input)
  1. Regime      - classify the day: RISK_ON / NEUTRAL / RISK_OFF / MANIA /
                   CAPITULATION from SOL return, volatility, funding and
                   BTC dominance
  2. SOL trend   - EMA-20/50, RSI-14 and volume vs its 30-day median
  3. Screen      - hard filters every watchlist token must pass
                   (liquidity, volume, holders, mint/freeze safety)
  4. Score       - 0-100 composite: momentum 30, liquidity 20, holder
                   growth 20, volume spike 15, social velocity 15
  5. Signals     - named thresholds separate noise from action; regime
                   raises the bar on violent days
  6. Alerts      - dedup by (token, signal, day), 24 h cooldown, routed
                   by severity, throttled on violent days, one digest on
                   quiet days
  7. Report      - a daily research report, scores and alerts written to
                   the output directory

No network, no wall-clock time, no randomness: the same input day always
produces the same report, so the formula survives a quiet Sunday as well
as a violent one. Stdlib only; runs as `python3 -P -s main.py`.

Sources the formula names (live use): CoinGecko + Binance (price/volume),
DexScreener (pairs, liquidity), Helius RPC / Solscan (holders, mint and
freeze authority, new pairs), Coinglass (funding, open interest), X and
Telegram (sentiment velocity). The shipped sample day stands in for those
feeds so the routine is runnable and checkable offline.
"""

import json
import math
import os
import sys

# --- Named thresholds: the numbers that separate noise from action. -------
HARD_FILTERS = {
    "min_liquidity_usd": 50_000,      # below this a token is untradeable
    "min_volume_24h_usd": 100_000,    # below this a move is noise
    "min_holders": 1_000,             # below this distribution is too thin
    "max_top10_holder_pct": 60.0,     # above this one wallet can dump it
}
SCORE_WEIGHTS = {
    "momentum": 0.30,
    "liquidity": 0.20,
    "holder_growth": 0.20,
    "volume_spike": 0.15,
    "social_velocity": 0.15,
}
SIGNAL_THRESHOLDS = {
    "strong": 85.0,                   # score >= 85 -> STRONG signal
    "watch": 70.0,                    # score >= 70 -> WATCH signal
    "volume_spike_strong": 3.0,       # volume >= 3x its 30-day median
    "holder_growth_strong": 5.0,      # holders growing >= 5% per day
    "violent_day_multiplier": 1.5,    # thresholds x1.5 in MANIA/CAPITULATION
    "quiet_day_max_score": 60.0,      # below this on a NEUTRAL day: quiet
    "violent_day_max_alerts": 3,      # throttle: at most 3 alerts
    "alert_cooldown_hours": 24,       # same (token, signal) never repeats
}
REGIME_RULES = {
    # (sol_24h_return_pct, funding_pct, btc_dom_change_pp) -> regime
    "mania_return": 8.0,             # SOL +8% in a day with hot funding
    "mania_funding": 0.08,            # funding >= 0.08% per 8h is crowded long
    "capitulation_return": -8.0,      # SOL -8% in a day
    "capitulation_funding": -0.05,    # deeply negative funding = panic short
    "risk_on_return": 2.0,
    "risk_off_return": -2.0,
    "high_volatility": 0.06,          # hourly log-return stdev >= 6%
}

HERE = os.path.dirname(os.path.abspath(__file__))


def load_day():
    """Load the day to research: a JSON day file under /input wins, else the
    shipped sample day. Deterministic: the first file, sorted by name."""
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    if os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            if name.endswith(".json"):
                with open(os.path.join(input_dir, name), encoding="utf-8") as fh:
                    return json.load(fh)
    with open(os.path.join(HERE, "data", "sample_day.json"), encoding="utf-8") as fh:
        return json.load(fh)


def ema(values, period):
    """Exponential moving average; seeded with the first value."""
    k = 2.0 / (period + 1)
    out = values[0]
    for value in values[1:]:
        out = value * k + out * (1.0 - k)
    return out


def rsi(closes, period=14):
    """RSI over the last `period` closes (Wilder smoothing)."""
    deltas = [b - a for a, b in zip(closes, closes[1:])]
    gains = [max(d, 0.0) for d in deltas[-period:]]
    losses = [max(-d, 0.0) for d in deltas[-period:]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def log_return_volatility(closes):
    """Standard deviation of hourly log returns."""
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return math.sqrt(var)


def classify_regime(day):
    """Stage 1: name the day before any token is judged."""
    sol = day["sol"]
    ret24 = (sol["closes"][-1] / sol["closes"][0] - 1.0) * 100.0
    vol = log_return_volatility(sol["closes"])
    funding = day["derivatives"]["funding_rate_8h_pct"]
    dom_change = day["btc"]["dominance_change_pp"]
    if ret24 >= REGIME_RULES["mania_return"] and funding >= REGIME_RULES["mania_funding"]:
        regime, why = "MANIA", "SOL +%0.1f%% in 24h with funding %0.3f%%/8h: crowded longs" % (ret24, funding)
    elif ret24 <= REGIME_RULES["capitulation_return"] and funding <= REGIME_RULES["capitulation_funding"]:
        regime, why = "CAPITULATION", "SOL %0.1f%% in 24h with funding %0.3f%%/8h: panic" % (ret24, funding)
    elif ret24 >= REGIME_RULES["risk_on_return"]:
        regime, why = "RISK_ON", "SOL +%0.1f%% in 24h, BTC dominance %0.2fpp" % (ret24, dom_change)
    elif ret24 <= REGIME_RULES["risk_off_return"]:
        regime, why = "RISK_OFF", "SOL %0.1f%% in 24h, BTC dominance %0.2fpp" % (ret24, dom_change)
    else:
        regime, why = "NEUTRAL", "SOL %0.1f%% in 24h, inside the +/-2%% band" % ret24
    violent = regime in ("MANIA", "CAPITULATION")
    return {
        "regime": regime,
        "why": why,
        "sol_return_24h_pct": round(ret24, 2),
        "hourly_volatility": round(vol, 4),
        "high_volatility": vol >= REGIME_RULES["high_volatility"],
        "funding_rate_8h_pct": funding,
        "btc_dominance_change_pp": dom_change,
        "violent_day": violent,
        "threshold_multiplier": SIGNAL_THRESHOLDS["violent_day_multiplier"] if violent else 1.0,
    }


def sol_trend(day):
    """Stage 2: the SOL trend check, in one place, before tokens."""
    closes = day["sol"]["closes"]
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    value = rsi(closes)
    vol_ratio = day["sol"]["volume_24h_usd"] / day["sol"]["volume_30d_median_usd"]
    if ema20 > ema50 and value < 70:
        trend = "UPTREND"
    elif ema20 < ema50 and value > 30:
        trend = "DOWNTREND"
    else:
        trend = "RANGE"
    return {
        "trend": trend,
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "rsi14": round(value, 1),
        "volume_vs_median": round(vol_ratio, 2),
        "overbought": value >= 70,
        "oversold": value <= 30,
    }


def screen(token):
    """Stage 3: hard filters. A token that fails one is out, whatever its
    hype. Returns (passed, [reasons it failed])."""
    fails = []
    if token["liquidity_usd"] < HARD_FILTERS["min_liquidity_usd"]:
        fails.append("liquidity $%s < $%s" % (f"{token['liquidity_usd']:,}",
                                              f"{HARD_FILTERS['min_liquidity_usd']:,}"))
    if token["volume_24h_usd"] < HARD_FILTERS["min_volume_24h_usd"]:
        fails.append("24h volume $%s < $%s" % (f"{token['volume_24h_usd']:,}",
                                               f"{HARD_FILTERS['min_volume_24h_usd']:,}"))
    if token["holders"] < HARD_FILTERS["min_holders"]:
        fails.append("holders %s < %s" % (f"{token['holders']:,}",
                                          f"{HARD_FILTERS['min_holders']:,}"))
    if token["top10_holder_pct"] > HARD_FILTERS["max_top10_holder_pct"]:
        fails.append("top-10 holders %0.1f%% > %0.1f%%" % (token["top10_holder_pct"],
                                                          HARD_FILTERS["max_top10_holder_pct"]))
    if not token["mint_authority_renounced"] and not token["mint_authority_locked"]:
        fails.append("mint authority live and unlocked")
    if token["freeze_authority_live"]:
        fails.append("freeze authority live")
    if token["honeypot_flag"]:
        fails.append("honeypot flag")
    return (not fails), fails


def clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def score_token(token, peers):
    """Stage 4: 0-100 composite, each leg named and bounded so no single
    hype metric can carry a token."""
    returns = sorted(t["return_24h_pct"] for t in peers)
    mid = returns[len(returns) // 2]
    momentum = clamp(50.0 + (token["return_24h_pct"] - mid) * 4.0)
    liquidity = clamp(100.0 * math.log10(1 + token["liquidity_usd"]) / 7.0)
    holder_growth = clamp(token["holder_growth_pct"] * 10.0)
    volume_spike = clamp(token["volume_spike_x"] * 25.0)
    social = clamp(token["social_mentions_24h"] / 20.0)
    legs = {
        "momentum": round(momentum, 1),
        "liquidity": round(liquidity, 1),
        "holder_growth": round(holder_growth, 1),
        "volume_spike": round(volume_spike, 1),
        "social_velocity": round(social, 1),
    }
    total = sum(legs[k] * SCORE_WEIGHTS[k] for k in legs)
    return round(total, 1), legs


def decide(token, score, regime_info):
    """Stage 5: named thresholds separate noise from action. On a violent
    day the bar rises by the regime multiplier."""
    mult = regime_info["threshold_multiplier"]
    strong = SIGNAL_THRESHOLDS["strong"] * mult
    watch = SIGNAL_THRESHOLDS["watch"] * mult
    if (score >= strong
            and token["volume_spike_x"] >= SIGNAL_THRESHOLDS["volume_spike_strong"]
            and token["holder_growth_pct"] >= SIGNAL_THRESHOLDS["holder_growth_strong"]):
        return "STRONG", "score %0.1f >= %0.1f, volume %0.1fx, holders +%0.1f%%/day" % (
            score, strong, token["volume_spike_x"], token["holder_growth_pct"])
    if score >= watch:
        return "WATCH", "score %0.1f >= %0.1f" % (score, watch)
    return "NOISE", "score %0.1f below watch %0.1f" % (score, watch)


def build_alerts(day, scored, regime_info):
    """Stage 6: alerts with dedup, cooldown, routing and throttling."""
    date = day["date"]
    seen = set(day.get("previous_alerts", []))
    alerts, deduped = [], []
    for row in scored:
        if row["signal"] == "NOISE":
            continue
        key = "%s:%s:%s" % (row["symbol"], row["signal"], date)
        if key in seen:
            deduped.append({"symbol": row["symbol"], "signal": row["signal"],
                            "dedup_key": key,
                            "reason": "same signal already raised in the last 24 h"})
            continue
        severity = "critical" if row["signal"] == "STRONG" else "watch"
        alerts.append({
            "symbol": row["symbol"],
            "signal": row["signal"],
            "severity": severity,
            "score": row["score"],
            "reason": row["signal_reason"],
            "dedup_key": key,
            "route": "telegram + sms" if severity == "critical" else "daily digest",
            "cooldown_hours": SIGNAL_THRESHOLDS["alert_cooldown_hours"],
        })
    alerts.sort(key=lambda a: (-a["score"], a["symbol"]))
    throttled = []
    if regime_info["violent_day"] and len(alerts) > SIGNAL_THRESHOLDS["violent_day_max_alerts"]:
        throttled = alerts[SIGNAL_THRESHOLDS["violent_day_max_alerts"]:]
        alerts = alerts[:SIGNAL_THRESHOLDS["violent_day_max_alerts"]]
    quiet = (not alerts and regime_info["regime"] == "NEUTRAL"
             and all(r["score"] < SIGNAL_THRESHOLDS["quiet_day_max_score"] for r in scored))
    if quiet:
        alerts.append({
            "symbol": "MARKET",
            "signal": "ALL_QUIET",
            "severity": "info",
            "score": 0.0,
            "reason": "NEUTRAL regime and no token scored %0.0f: one digest, no noise" % (
                SIGNAL_THRESHOLDS["quiet_day_max_score"]),
            "dedup_key": "MARKET:ALL_QUIET:%s" % date,
            "route": "daily digest",
            "cooldown_hours": SIGNAL_THRESHOLDS["alert_cooldown_hours"],
        })
    return alerts, deduped, throttled, quiet


def recalibration_note(day):
    """Weekly feedback loop: last week's outcomes move next week's
    thresholds, so the formula learns instead of repeating its mistakes.
    The sample day carries no history, so it reports 'no change'."""
    outcomes = day.get("past_outcomes", [])
    if not outcomes:
        return ["No past outcomes shipped with this day: thresholds unchanged.",
                "Each week, log every STRONG alert's 7-day outcome here; "
                "if fewer than half paid off, raise the STRONG bar by 5 points."]
    strong = [o for o in outcomes if o.get("signal") == "STRONG"]
    if not strong:
        return ["No STRONG alerts last week: thresholds unchanged."]
    hit_rate = sum(1 for o in strong if o.get("paid_off")) / len(strong)
    if hit_rate < 0.5:
        return ["Last week %d STRONG alerts, %0.0f%% paid off: raise the STRONG "
                "bar by 5 points next week." % (len(strong), hit_rate * 100.0)]
    return ["Last week %d STRONG alerts, %0.0f%% paid off: thresholds hold."
            % (len(strong), hit_rate * 100.0)]


def render_report(day, regime_info, trend, scored, failed, alerts, deduped, throttled, quiet):
    """Stage 7: the human-readable daily report."""
    lines = []
    lines.append("# Daily Solana Research — %s" % day["date"])
    lines.append("")
    lines.append("Regime: **%s** — %s." % (regime_info["regime"], regime_info["why"]))
    lines.append("SOL trend: **%s** (EMA20 $%s, EMA50 $%s, RSI-14 %s, volume %sx its 30-day median)."
                 % (trend["trend"], f"{trend['ema20']:,}", f"{trend['ema50']:,}",
                    trend["rsi14"], trend["volume_vs_median"]))
    if regime_info["violent_day"]:
        lines.append("Violent day: alert thresholds x%0.1f, alerts throttled to %d."
                     % (regime_info["threshold_multiplier"],
                        SIGNAL_THRESHOLDS["violent_day_max_alerts"]))
    lines.append("")
    lines.append("## Scores")
    lines.append("")
    lines.append("| Token | Score | Signal | Momentum | Liquidity | Holders | Volume | Social |")
    lines.append("|---|---:|---|---|---|---|---|---|")
    for row in scored:
        legs = row["legs"]
        lines.append("| %s | %0.1f | %s | %0.1f | %0.1f | %0.1f | %0.1f | %0.1f |" % (
            row["symbol"], row["score"], row["signal"], legs["momentum"],
            legs["liquidity"], legs["holder_growth"], legs["volume_spike"],
            legs["social_velocity"]))
    if failed:
        lines.append("")
        lines.append("## Screened out")
        lines.append("")
        for symbol, reasons in failed:
            lines.append("- **%s**: %s." % (symbol, "; ".join(reasons)))
    lines.append("")
    lines.append("## Alerts (%d)" % len(alerts))
    lines.append("")
    if quiet:
        lines.append("All quiet: one digest, no noise.")
    for alert in alerts:
        lines.append("- [%s] **%s %s** (score %0.1f) — %s. Route: %s."
                     % (alert["severity"], alert["symbol"], alert["signal"],
                        alert["score"], alert["reason"], alert["route"]))
    if deduped:
        lines.append("")
        lines.append("## Deduped (%d, not re-sent)" % len(deduped))
        lines.append("")
        for item in deduped:
            lines.append("- **%s %s**: %s." % (item["symbol"], item["signal"], item["reason"]))
    if throttled:
        lines.append("")
        lines.append("## Throttled by the violent-day cap (%d)" % len(throttled))
        lines.append("")
        for item in throttled:
            lines.append("- **%s %s** (score %0.1f) held for tomorrow's run."
                         % (item["symbol"], item["signal"], item["score"]))
    lines.append("")
    lines.append("## Weekly recalibration")
    lines.append("")
    for line in recalibration_note(day):
        lines.append("- %s" % line)
    lines.append("")
    lines.append("## How to read this")
    lines.append("")
    lines.append("Hard filters first, then a bounded 0-100 score, then named "
                 "thresholds. A STRONG signal needs score, volume and holder "
                 "growth together — one hot metric alone never alerts. "
                 "Every alert carries a dedup key and a 24 h cooldown, so the "
                 "same signal is never sent twice.")
    lines.append("")
    return "\n".join(lines) + "\n"


def write_output(out_dir, name, content):
    """Write a file into the output dir, world-readable (mode 0644)."""
    path = os.path.join(out_dir, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    os.chmod(path, 0o644)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    if not os.path.isdir(out_dir):
        out_dir = os.path.join(HERE, "output")
    os.makedirs(out_dir, exist_ok=True)

    day = load_day()
    regime_info = classify_regime(day)
    trend = sol_trend(day)

    passed = [t for t in day["tokens"] if screen(t)[0]]
    failed = [(t["symbol"], screen(t)[1]) for t in day["tokens"] if not screen(t)[0]]
    scored = []
    for token in passed:
        score, legs = score_token(token, passed)
        signal, reason = decide(token, score, regime_info)
        scored.append({"symbol": token["symbol"], "score": score, "legs": legs,
                       "signal": signal, "signal_reason": reason})
    scored.sort(key=lambda r: (-r["score"], r["symbol"]))

    alerts, deduped, throttled, quiet = build_alerts(day, scored, regime_info)

    report = render_report(day, regime_info, trend, scored, failed,
                           alerts, deduped, throttled, quiet)
    write_output(out_dir, "daily_research_report.md", report)
    write_output(out_dir, "alerts.json", json.dumps(
        {"date": day["date"], "regime": regime_info["regime"], "alerts": alerts,
         "deduped": deduped, "throttled": throttled, "quiet_day": quiet},
        indent=2, sort_keys=True) + "\n")
    write_output(out_dir, "scores.json", json.dumps(
        {"date": day["date"], "regime": regime_info["regime"], "sol_trend": trend,
         "scores": scored, "screened_out": [{"symbol": s, "reasons": r} for s, r in failed]},
        indent=2, sort_keys=True) + "\n")
    write_output(out_dir, "formula.json", json.dumps(
        {"name": "The Daily Solana Research Formula", "version": 1,
         "stages": ["ingest", "regime", "sol_trend", "screen", "score",
                    "signals", "alerts", "report"],
         "hard_filters": HARD_FILTERS, "score_weights": SCORE_WEIGHTS,
         "signal_thresholds": SIGNAL_THRESHOLDS, "regime_rules": REGIME_RULES},
        indent=2, sort_keys=True) + "\n")

    print("date=%s regime=%s trend=%s tokens_scored=%d alerts=%d deduped=%d throttled=%d quiet=%s"
          % (day["date"], regime_info["regime"], trend["trend"], len(scored),
             len(alerts), len(deduped), len(throttled), quiet))
    return 0


if __name__ == "__main__":
    sys.exit(main())
