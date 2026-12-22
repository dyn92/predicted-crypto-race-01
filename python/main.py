#!/usr/bin/env python3
"""Northstar Crypto Momentum II — live paper-trading bot for predicted.gg.

Strategy (long only, built for the MPPM gamma=10 score, which punishes
variance hard): follow short-horizon momentum on BTC-USD, ETH-USD and
SOL-USD, keep each position small, cut losers quickly, and be flat
before the race window closes.

Signal, from 1-minute closes on a public price feed:
  * trend  = EMA(5) above EMA(13)
  * thrust = 15-minute return above +0.05%
Enter long when both agree. Exit when the trend flips, when the trade
is down 1.2% from entry (hard stop), or when it is up 1.8% (bank the
move; the score prefers steady compounding over lottery swings).

Risk rails:
  * at most 8% of equity in any single symbol
  * at most one open position per symbol, never averaged down
  * every position flattened 10 minutes before RACE_END_UTC
  * every order tagged mf1.<commit8>.<n> with a persisted counter

Environment:
  CT_API_KEY / PREDICTED_API_KEY   agent key for api.predicted.gg
  PREDICTED_API_URL / CT_API_URL   API base (default https://api.predicted.gg)
  RACE_COMMIT8                     first 8 hex chars of the submitted commit
  RACE_END_UTC                     race end, e.g. 2026-12-23T12:00:00Z
  BOT_STATE_FILE                   counter/entry state (default ./bot-state.json)
  POLL_SEC                         seconds between scans (default 60)
  ONCE=1                           run a single scan, then exit
  DRY_RUN=1                        print intended orders, send nothing

Standard library only. Run `python3 python/main.py --selftest` for an
offline check of the signal and sizing maths on synthetic prices.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SYMBOLS = ("BTC-USD", "ETH-USD", "SOL-USD")
ASSET_CLASS = "crypto"
MAX_POSITION_FRAC = 0.08          # 8% of equity per symbol, hard cap
STOP_LOSS_FRAC = 0.012            # exit at -1.2% from entry
TAKE_PROFIT_FRAC = 0.018          # exit at +1.8% from entry
TRAIL_FRAC = 0.007                # once +0.9% up, exit 0.7% below the peak
TRAIL_ARM_FRAC = 0.009
COOLDOWN_SEC = 600                # no re-entry for 10 min after an exit
MIN_THRUST = 0.0005               # 15m return must exceed +0.05%
FAST_EMA = 5
SLOW_EMA = 13
FLATTEN_BEFORE_END = timedelta(minutes=10)
CANDLE_URL = "https://api.exchange.coinbase.com/products/{symbol}/candles?granularity=60"


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def env_first(*names: str, default: str = "") -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return default


def parse_utc(text: str) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def ema_series(values: list[float], span: int) -> list[float]:
    """Exponential moving average, seeded with the first value."""
    if not values:
        return []
    k = 2.0 / (span + 1.0)
    out = [values[0]]
    for value in values[1:]:
        out.append(out[-1] + k * (value - out[-1]))
    return out


# --------------------------------------------------------------------------
# signal
# --------------------------------------------------------------------------

@dataclass
class Signal:
    symbol: str
    last: float
    trend_up: bool
    thrust_15m: float

    @property
    def wants_long(self) -> bool:
        return self.trend_up and self.thrust_15m > MIN_THRUST


def evaluate(symbol: str, closes: list[float]) -> Signal | None:
    """Turn a list of 1-minute closes (oldest first) into a signal."""
    if len(closes) < SLOW_EMA + 16:
        return None
    fast = ema_series(closes, FAST_EMA)[-1]
    slow = ema_series(closes, SLOW_EMA)[-1]
    quarter_ago = closes[-16]
    thrust = (closes[-1] / quarter_ago - 1.0) if quarter_ago > 0 else 0.0
    return Signal(symbol=symbol, last=closes[-1],
                  trend_up=fast > slow, thrust_15m=thrust)


def exit_reason(entry_price: float, signal: Signal,
                peak_price: float = 0.0) -> str | None:
    """Why an open long should close now, or None to keep holding."""
    if entry_price <= 0:
        return "unknown entry price"
    move = signal.last / entry_price - 1.0
    if move <= -STOP_LOSS_FRAC:
        return f"stop-loss {move:+.2%}"
    if move >= TAKE_PROFIT_FRAC:
        return f"take-profit {move:+.2%}"
    peak = max(peak_price, signal.last)
    if (peak / entry_price - 1.0 >= TRAIL_ARM_FRAC
            and signal.last <= peak * (1.0 - TRAIL_FRAC)):
        return f"trailing exit {move:+.2%} (peak {peak:.4f})"
    if not signal.trend_up:
        return "trend flipped down"
    return None


def position_qty(equity: float, price: float) -> float:
    """Units to buy so the position is worth MAX_POSITION_FRAC of equity."""
    if equity <= 0 or price <= 0:
        return 0.0
    return (equity * MAX_POSITION_FRAC) / price


# --------------------------------------------------------------------------
# predicted.gg client
# --------------------------------------------------------------------------

class PredictedClient:
    def __init__(self, base_url: str, api_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _call(self, method: str, path: str,
              payload: dict[str, Any] | None = None) -> Any:
        body = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(
            self.base_url + path, data=body, method=method,
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json",
                     "User-Agent": "northstar-crypto-momentum-ii/2.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode() or "{}")

    def equity(self) -> float:
        account = self._call("GET", "/v1/account")
        for key in ("equity", "equity_usd", "balance", "cash"):
            if account.get(key) is not None:
                return float(account[key])
        return 0.0

    def positions(self) -> dict[str, float]:
        raw = self._call("GET", "/v1/positions")
        items = raw.get("positions", raw) if isinstance(raw, dict) else raw
        held: dict[str, float] = {}
        for item in items or []:
            qty = float(item.get("qty") or 0.0)
            if qty != 0.0:
                held[str(item["symbol"])] = qty
        return held

    def market_order(self, symbol: str, side: str, qty: float,
                     client_order_id: str) -> Any:
        return self._call("POST", "/v1/orders", {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "asset_class": ASSET_CLASS,
            "side": side,
            "type": "market",
            "qty": f"{qty:.6f}",
            "time_in_force": "gtc",
        })


def fetch_closes(symbol: str, limit: int = 60) -> list[float]:
    """Recent 1-minute closes, oldest first, from a public feed."""
    url = CANDLE_URL.format(symbol=symbol)
    request = urllib.request.Request(
        url, headers={"User-Agent": "northstar-crypto-momentum-ii/2.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        rows = json.loads(response.read().decode())
    # Coinbase rows: [time, low, high, open, close, volume], newest first.
    closes = [float(row[4]) for row in rows[:limit]]
    closes.reverse()
    return closes


# --------------------------------------------------------------------------
# bot state (order counter + entry prices survive restarts)
# --------------------------------------------------------------------------

@dataclass
class BotState:
    path: Path
    counter: int = 0
    entries: dict[str, float] = field(default_factory=dict)
    peaks: dict[str, float] = field(default_factory=dict)
    cooldown_until: dict[str, float] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "BotState":
        state = cls(path=path)
        try:
            saved = json.loads(path.read_text())
            state.counter = int(saved.get("counter", 0))
            for name in ("entries", "peaks", "cooldown_until"):
                setattr(state, name, {str(k): float(v) for k, v in
                                      (saved.get(name) or {}).items()})
        except (OSError, ValueError, TypeError):
            pass
        return state

    def save(self) -> None:
        self.path.write_text(json.dumps(
            {"counter": self.counter, "entries": self.entries,
             "peaks": self.peaks, "cooldown_until": self.cooldown_until},
            indent=1))

    def next_tag(self, commit8: str) -> str:
        self.counter += 1
        self.save()
        return f"mf1.{commit8}.{self.counter}"


# --------------------------------------------------------------------------
# one scan
# --------------------------------------------------------------------------

def scan(client: PredictedClient, state: BotState, commit8: str,
         race_end: datetime | None, dry_run: bool) -> None:
    now = datetime.now(timezone.utc)
    flattening = race_end is not None and now >= race_end - FLATTEN_BEFORE_END
    equity = client.equity()
    held = client.positions()
    log(f"scan equity={equity:.2f} held={held or '{}'}"
        + (" FLATTENING" if flattening else ""))

    for symbol in SYMBOLS:
        try:
            signal = evaluate(symbol, fetch_closes(symbol))
        except (urllib.error.URLError, ValueError, IndexError) as exc:
            log(f"{symbol}: price feed error {exc!r}; skipping")
            continue
        if signal is None:
            log(f"{symbol}: not enough candles yet")
            continue
        qty_held = held.get(symbol, 0.0)
        log(f"{symbol}: last={signal.last:.4f} trend_up={signal.trend_up} "
            f"thrust15m={signal.thrust_15m:+.3%} held={qty_held:g}")

        if qty_held > 0:
            state.peaks[symbol] = max(state.peaks.get(symbol, 0.0), signal.last)
            reason = ("race ending, flatten" if flattening
                      else exit_reason(state.entries.get(symbol, 0.0), signal,
                                       state.peaks[symbol]))
            if reason:
                tag = state.next_tag(commit8)
                log(f"{symbol}: SELL {qty_held:g} ({reason}) tag={tag}")
                if not dry_run:
                    client.market_order(symbol, "sell", qty_held, tag)
                state.entries.pop(symbol, None)
                state.peaks.pop(symbol, None)
                state.cooldown_until[symbol] = time.time() + COOLDOWN_SEC
                state.save()
            else:
                state.save()
            continue

        if flattening or not signal.wants_long:
            continue
        if time.time() < state.cooldown_until.get(symbol, 0.0):
            log(f"{symbol}: signal up but in post-exit cooldown")
            continue
        qty = position_qty(equity, signal.last)
        if qty <= 0:
            continue
        tag = state.next_tag(commit8)
        log(f"{symbol}: BUY {qty:.6f} (~{qty * signal.last:.2f} USD, "
            f"{MAX_POSITION_FRAC:.0%} of equity) tag={tag}")
        if not dry_run:
            client.market_order(symbol, "buy", qty, tag)
        state.entries[symbol] = signal.last
        state.peaks[symbol] = signal.last
        state.save()


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    api_key = env_first("CT_API_KEY", "PREDICTED_API_KEY")
    if not api_key:
        log("missing CT_API_KEY / PREDICTED_API_KEY")
        return 2
    commit8 = env_first("RACE_COMMIT8")
    if len(commit8) != 8:
        log("RACE_COMMIT8 must be the first 8 hex chars of the submitted commit")
        return 2
    client = PredictedClient(
        env_first("PREDICTED_API_URL", "CT_API_URL",
                  default="https://api.predicted.gg"), api_key)
    state = BotState.load(Path(env_first("BOT_STATE_FILE",
                                         default="bot-state.json")))
    race_end = parse_utc(env_first("RACE_END_UTC"))
    poll_sec = max(15, int(env_first("POLL_SEC", default="60")))
    dry_run = env_first("DRY_RUN") == "1"
    once = env_first("ONCE") == "1"
    log(f"starting commit8={commit8} race_end={race_end} dry_run={dry_run}")
    while True:
        try:
            scan(client, state, commit8, race_end, dry_run)
        except Exception as exc:  # keep the bot alive through API hiccups
            log(f"scan failed: {exc!r}")
        if once:
            return 0
        time.sleep(poll_sec)


# --------------------------------------------------------------------------
# offline self-test
# --------------------------------------------------------------------------

def selftest() -> int:
    rising = [100.0 * (1.001 ** i) for i in range(60)]
    sig = evaluate("BTC-USD", rising)
    assert sig is not None and sig.wants_long, sig
    assert exit_reason(sig.last * 0.995, sig) is None  # +0.5%: hold
    crashed = Signal("BTC-USD", 98.0, trend_up=True, thrust_15m=0.0)
    assert "stop-loss" in (exit_reason(100.0, crashed) or "")
    pumped = Signal("BTC-USD", 102.0, trend_up=True, thrust_15m=0.01)
    assert "take-profit" in (exit_reason(100.0, pumped) or "")
    flat = [100.0] * 60
    sig_flat = evaluate("ETH-USD", flat)
    assert sig_flat is not None and not sig_flat.wants_long
    faded = Signal("SOL-USD", 100.4, trend_up=True, thrust_15m=0.001)
    assert "trailing" in (exit_reason(100.0, faded, peak_price=101.2) or "")
    qty = position_qty(100_000.0, 50_000.0)
    assert abs(qty * 50_000.0 - 8_000.0) < 1e-6, qty  # exactly 8% of equity
    print("selftest OK: momentum entry, stop, take-profit, flat market, 8% sizing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
