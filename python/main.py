#!/usr/bin/env python3
"""Live paper-trading bot for predicted.gg make.fun races.

Strategy (MPPM gamma=10 aware): small, diversified momentum positions only.
- External prices: Kraken public ticker (crypto) / Stooq delayed quotes (stocks).
- Signal: ~45-min momentum + price above EMA; enter in tranches, exit on
  momentum flip, stop-loss or take-profit. Max 2 concurrent symbols, each
  capped at a small fraction of equity (never all-in, no leverage, no shorts).
- Every race order tagged client_order_id=mf1.<commit8>.<n>.
- Flattens before the deadline; guarantees >=10 fills with tiny fallback
  slices if signals stay quiet late in the window.
Env: PREDICTED_SLUG, ASSET_CLASS, TRADE_SYMBOLS, RACE_COMMIT8, RACE_END_UTC,
     CRED_FILE (json with api_key) or CT_API_KEY, STATE_FILE, POLL_SEC.
Paper only: predicted.gg moves no real money.
"""
import csv, io, json, os, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
SLUG = os.environ["PREDICTED_SLUG"]
ASSET = os.environ.get("ASSET_CLASS", "crypto")
SYMBOLS = [s.strip() for s in os.environ.get("TRADE_SYMBOLS", "BTC-USD,ETH-USD,SOL-USD").split(",") if s.strip()]
COMMIT8 = os.environ["RACE_COMMIT8"]
END = datetime.fromisoformat(os.environ["RACE_END_UTC"].replace("Z", "+00:00"))
POLL = int(os.environ.get("POLL_SEC", "60"))
STATE_FILE = os.environ.get("STATE_FILE", f"/tmp/{SLUG}-bot-state.json")
MAX_FRAC = float(os.environ.get("MAX_POSITION_FRAC", "0.08"))   # per symbol
MAX_POS = int(os.environ.get("MAX_POSITIONS", "2"))
STOP = float(os.environ.get("STOP_LOSS", "0.012"))
TAKE = float(os.environ.get("TAKE_PROFIT", "0.018"))
MOM_TH = float(os.environ.get("MOM_THRESHOLD", "0.0012" if ASSET == "crypto" else "0.0008"))

if os.environ.get("CT_API_KEY"):
    KEY = os.environ["CT_API_KEY"]
else:
    KEY = json.loads(open(os.environ["CRED_FILE"]).read())["api_key"]

def log(*a): print(datetime.now(timezone.utc).isoformat(), *a, flush=True)

def api(method, path, body=None):
    r = urllib.request.Request(API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) northstar-bot/1.0", "Content-Type": "application/json", "Authorization": f"Bearer {KEY}"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read().decode() or "{}")
        except Exception: return e.code, {}
    except Exception as e:
        # Transient connection drops happen behind the proxy; one retry is
        # safe for reads and for orders (client_order_id is idempotent).
        log("api error, retrying once", path, e)
        time.sleep(2)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except Exception as e2:
            log("api error after retry", path, e2); return 0, {}

def fetch_prices():
    prices = {}
    try:
        if ASSET == "crypto":
            pairs = {"BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD",
                     "XRP-USD": "XRPUSD", "DOGE-USD": "DOGEUSD", "ADA-USD": "ADAUSD"}
            q = ",".join(pairs[s] for s in SYMBOLS if s in pairs)
            with urllib.request.urlopen(urllib.request.Request(f"https://api.kraken.com/0/public/Ticker?pair={q}", headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
                d = json.load(r)["result"]
            aliases = {"XXBTZUSD": "BTC-USD", "XBTUSD": "BTC-USD", "XETHZUSD": "ETH-USD",
                       "ETHUSD": "ETH-USD", "SOLUSD": "SOL-USD", "XXRPZUSD": "XRP-USD",
                       "XDGUSD": "DOGE-USD", "ADAUSD": "ADA-USD"}
            for pair, v in d.items():
                sym = aliases.get(pair)
                if sym: prices[sym] = float(v["c"][0])
        else:
            for sym in SYMBOLS:
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=5m&range=1d"
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    meta = json.load(r)["chart"]["result"][0]["meta"]
                prices[sym] = float(meta["regularMarketPrice"])
    except Exception as e:
        log("price fetch error", e)
    return prices

class Bot:
    def __init__(self):
        self.state = {"n": 0, "history": {}, "entries": {}, "tranches": {}, "fills_seen": 0}
        if os.path.exists(STATE_FILE):
            try: self.state.update(json.loads(open(STATE_FILE).read()))
            except Exception: pass
        # resume counter from server orders
        st, page = api("GET", "/v1/orders?limit=100")
        if st == 200:
            for o in page.get("items", []):
                cid = o.get("client_order_id", "")
                if cid.startswith(f"mf1.{COMMIT8}."):
                    try: self.state["n"] = max(self.state["n"], int(cid.rsplit(".", 1)[1]))
                    except Exception: pass
        self.seed_history()
        log("start", SLUG, ASSET, SYMBOLS, "commit8", COMMIT8, "counter", self.state["n"], "end", END.isoformat())


    def seed_history(self):
        """Seed ~2h of 5m closes so momentum works from the first tick."""
        try:
            if ASSET == "crypto":
                pairs = {"BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD"}
                for sym in SYMBOLS:
                    if sym not in pairs: continue
                    with urllib.request.urlopen(urllib.request.Request(f"https://api.kraken.com/0/public/OHLC?pair={pairs[sym]}&interval=5", headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
                        d = json.load(r)["result"]
                    rows = [v for k, v in d.items() if k != "last"][0][-24:]
                    self.state["history"][sym] = [[float(r_[0]), float(r_[4])] for r_ in rows]
            else:
                for sym in SYMBOLS:
                    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=5m&range=1d"
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=20) as r:
                        res = json.load(r)["chart"]["result"][0]
                    ts = res.get("timestamp", []); closes = res["indicators"]["quote"][0]["close"]
                    pts = [[float(a), float(b)] for a, b in zip(ts, closes) if b]
                    self.state["history"][sym] = pts[-24:]
            log("seeded history", {k: len(v) for k, v in self.state["history"].items()})
        except Exception as e:
            log("seed history error", e)

    def save(self):
        tmp = STATE_FILE + ".tmp"; open(tmp, "w").write(json.dumps(self.state)); os.replace(tmp, STATE_FILE)

    def order(self, symbol, side, notional=None, qty=None):
        self.state["n"] += 1
        body = {"client_order_id": f"mf1.{COMMIT8}.{self.state['n']}", "symbol": symbol,
                "asset_class": ASSET, "side": side, "type": "market", "time_in_force": "gtc"}
        if notional is not None: body["notional"] = f"{notional:.2f}"
        else: body["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".")
        st, resp = api("POST", "/v1/orders", body)
        o = resp.get("order", {})
        log("order", st, body, "->", o.get("status"), o.get("id"), resp.get("code", ""), resp.get("message", ""))
        self.save()
        return st in (200, 201, 202)

    def account_positions(self):
        st, acct = api("GET", "/v1/account")
        equity = float(acct.get("equity") or acct.get("cash") or 100000) if st == 200 else 100000.0
        st, pos = api("GET", "/v1/positions")
        positions = {}
        items = pos.get("items", pos.get("positions", [])) if isinstance(pos, dict) else []
        for p in items:
            q = float(p.get("qty") or 0)
            if q != 0: positions[p["symbol"]] = {"qty": q, "mark": float(p.get("mark_price") or p.get("avg_price") or 0),
                                                  "avg": float(p.get("avg_price") or 0)}
        return equity, positions

    def fills(self):
        st, page = api("GET", "/v1/fills?limit=100")
        if st == 200:
            items = page.get("items", [])
            return len([f for f in items if f.get("asset_class", ASSET) == ASSET])
        return self.state.get("fills_seen", 0)

    def signal(self, sym):
        hist = self.state["history"].get(sym, [])
        if len(hist) < 8: return 0.0, 0.0
        now_ts, now_px = hist[-1]
        # price ~45 min ago (or oldest if younger, need >=10 min span)
        target = now_ts - 2700
        past = None
        for ts, px in hist:
            if ts <= target: past = px
            else: break
        if past is None:
            if now_ts - hist[0][0] < 600: return 0.0, 0.0
            past = hist[0][1]
        mom = now_px / past - 1
        ema = hist[0][1]
        for _, px in hist[1:]: ema = px * 0.08 + ema * 0.92
        return mom, (now_px / ema - 1)

    def run(self):
        while True:
            now = datetime.now(timezone.utc)
            secs_left = (END - now).total_seconds()
            if secs_left <= 0:
                log("race ended"); return
            prices = fetch_prices()
            ts = time.time()
            for sym, px in prices.items():
                h = self.state["history"].setdefault(sym, [])
                h.append([ts, px]); self.state["history"][sym] = [x for x in h if ts - x[0] < 7200]
            equity, positions = self.account_positions()
            fills = self.fills(); self.state["fills_seen"] = fills
            log(f"tick equity={equity:.2f} fills={fills} pos={ {k: round(v['qty'],6) for k,v in positions.items()} } prices={ {k: round(v,4) for k,v in prices.items()} } left={secs_left/3600:.2f}h")
            flatten = secs_left < 1800  # last 30 min: close everything, lock result
            if equity < 97000:
                # Hard drawdown guard: MPPM gamma=10 punishes variance, so a
                # 3% equity loss ends trading rather than digging deeper.
                flatten = True
                log("drawdown guard triggered, equity", equity)
            if ASSET == "stock":
                # NYSE regular session 14:30-21:00 UTC (winter); never send
                # orders outside it (they would only be rejected).
                mins = now.hour * 60 + now.minute
                if now.weekday() >= 5 or not (14 * 60 + 25 <= mins < 21 * 60):
                    log("stock market closed, waiting"); self.save(); time.sleep(POLL); continue
            # exits
            for sym, pos in list(positions.items()):
                px = prices.get(sym) or pos["mark"]
                if not px: continue
                entry = self.state["entries"].get(sym, pos["avg"] or px)
                pnl = px / entry - 1 if entry else 0
                mom, ema_dev = self.signal(sym)
                reason = None
                if flatten: reason = "flatten"
                elif pnl <= -STOP: reason = f"stop {pnl:.4f}"
                elif pnl >= TAKE: reason = f"take {pnl:.4f}"
                elif mom < -MOM_TH and ema_dev < 0: reason = f"mom-flip {mom:.4f}"
                if reason:
                    log("exit", sym, reason)
                    if self.order(sym, "sell", qty=pos["qty"]):
                        self.state["entries"].pop(sym, None); self.state["tranches"][sym] = 0
                    continue
                # add tranche if signal still strong and below target
                target = equity * MAX_FRAC
                cur = pos["qty"] * px
                tr = self.state["tranches"].get(sym, 1)
                if not flatten and tr < 3 and cur < target * 0.9 and mom > MOM_TH:
                    add = min(target - cur, target / 3)
                    if add > 200 and self.order(sym, "buy", notional=add):
                        self.state["tranches"][sym] = tr + 1
            # entries
            if not flatten and prices:
                ranked = sorted(SYMBOLS, key=lambda s: self.signal(s)[0], reverse=True)
                open_count = len(positions)
                for sym in ranked:
                    if open_count >= MAX_POS: break
                    if sym in positions or sym not in prices: continue
                    mom, ema_dev = self.signal(sym)
                    if mom > MOM_TH and ema_dev > 0:
                        notional = equity * MAX_FRAC / 3  # first of 3 tranches
                        log("enter", sym, f"mom={mom:.4f}", f"notional={notional:.0f}")
                        if self.order(sym, "buy", notional=notional):
                            self.state["entries"][sym] = prices[sym]
                            self.state["tranches"][sym] = 1
                            open_count += 1
                # fallback: guarantee >=10 fills late in window with tiny slices
                if fills < 10 and secs_left < 6 * 3600:
                    need = 12 - fills
                    # one tiny round-trip slice per tick on strongest symbol
                    sym = ranked[0] if ranked else SYMBOLS[0]
                    if sym in positions and positions[sym]["qty"] * (prices.get(sym) or 1) > 600:
                        px = prices.get(sym) or positions[sym]["mark"]
                        self.order(sym, "sell", qty=min(positions[sym]["qty"], 500 / px))
                    elif sym in prices:
                        if self.order(sym, "buy", notional=500):
                            self.state["entries"].setdefault(sym, prices[sym])
                    log("fallback fill slice, need", need)
            self.save()
            time.sleep(POLL)

if __name__ == "__main__":
    Bot().run()
