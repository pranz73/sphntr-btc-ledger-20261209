#!/usr/bin/env python3
"""Exact simulator for the BTC Ledger rules (integer math, next-open fills,
0.3% fee, score = floor(F * e_w / peak_w)). Written from RULES.txt.

Data: practice candles are USD (USDC x 10^12) per asset incl. BTC. The bot
sees BTC-quoted prices: open = floor(asset_open * 10^12 / btc_open),
close likewise; high = floor(asset_high * 10^12 / btc_low),
low = floor(asset_low * 10^12 / btc_high), widened to include open/close.
"""
import gzip, json, os, sys

SCALE = 10**12
START = 1_000_000_000_000
ASSETS = ["ETH", "SOL", "RAY"]
KIT = os.environ.get("KIT", os.path.expanduser(
    "~/workspace/makefun/kits/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit-20261205/"
    "u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit"))


def load_usd(asset):
    p = os.path.join(KIT, "dataset", "candles", asset + ".ndjson.gz")
    rows = []
    with gzip.open(p, "rt") as f:
        for line in f:
            d = json.loads(line)
            rows.append((d["t"], int(d["o"]), int(d["h"]), int(d["l"]), int(d["c"])))
    return rows


def quoted_steps():
    """Return list of steps; each step is a list of (asset, t, o, h, l, c) in pBTC."""
    btc = {r[0]: r for r in load_usd("BTC")}
    series = {a: {r[0]: r for r in load_usd(a)} for a in ASSETS}
    steps = []
    for t in sorted(btc):
        b = btc[t]
        step = []
        for a in ASSETS:
            r = series[a].get(t)
            if r is None:
                continue
            o = r[1] * SCALE // b[1]
            c = r[4] * SCALE // b[4]
            h = max(r[2] * SCALE // b[3], o, c)
            l = min(r[3] * SCALE // b[2], o, c)
            step.append((a, t, o, h, l, c))
        steps.append(step)
    return steps


def value(q, p):
    return q * p // SCALE


class Ledger:
    def __init__(self):
        self.btc = START
        self.pos = {a: 0 for a in ASSETS}       # qty in 1e-12 units
        self.last_close = {}
        self.pending = []                        # orders decided this step
        self.trades = 0

    def equity(self):
        e = self.btc
        for a, q in self.pos.items():
            if q and a in self.last_close:
                e += value(q, self.last_close[a])
        return e

    def decide(self, asset, action, pct):
        """Validate + queue an order decided on the current line. Returns True if queued."""
        if action == "hold":
            return False
        if action not in ("buy", "sell") or not isinstance(pct, int) or not (20 <= pct <= 100):
            return False
        e = self.equity()
        spend = e * pct // 100
        if action == "buy":
            reserved = sum(o["spend"] for o in self.pending if o["action"] == "buy")
            if spend > self.btc - reserved:
                return False
            self.pending.append({"action": "buy", "asset": asset, "spend": spend})
            return True
        # sell
        lc = self.last_close.get(asset, 0)
        if lc <= 0:
            return False
        qty = spend * SCALE // lc
        if qty >= self.pos[asset]:
            qty = self.pos[asset]
        if qty <= 0:
            return False
        self.pending.append({"action": "sell", "asset": asset, "qty": qty})
        return True

    def fill_pending(self, opens):
        """Fill queued orders at this step's opens, in decision order."""
        for o in self.pending:
            a = o["asset"]
            if a not in opens:
                continue
            op = opens[a]
            if o["action"] == "buy":
                qty = (o["spend"] * 9970 // 10000) * SCALE // op
                if qty <= 0:
                    continue
                self.btc -= o["spend"]
                self.pos[a] += qty
                self.trades += 1
            else:
                qty = min(o["qty"], self.pos[a])
                if qty <= 0:
                    continue
                proceeds = value(qty, op) * 9970 // 10000
                self.pos[a] -= qty
                self.btc += proceeds
                self.trades += 1
        self.pending = []

    def finalize(self):
        f = self.btc
        for a, q in self.pos.items():
            if q and a in self.last_close:
                f += value(q, self.last_close[a]) * 9970 // 10000
        return f


def run(strategy, steps):
    """strategy: object with decide(asset, candle, view) -> (action, pct|None).
    view exposes closes history per asset and ledger state (for sizing checks)."""
    led = Ledger()
    closes = {a: [] for a in ASSETS}
    equity_curve = [START]
    n = len(steps)
    for i, step in enumerate(steps):
        opens = {c[0]: c[2] for c in step}
        led.fill_pending(opens)
        for (a, t, o, h, l, c) in step:
            led.last_close[a] = c
            closes[a].append(c)
            action, pct = strategy.decide(a, (t, o, h, l, c), led, closes, i, n)
            led.decide(a, action, pct)
        equity_curve.append(led.equity())
    final = led.finalize()
    equity_curve.append(final)
    peak = equity_curve[0]
    worst_ratio_num, worst_ratio_den = equity_curve[0], equity_curve[0]
    for e in equity_curve:
        if e > peak:
            peak = e
        if e * worst_ratio_den < worst_ratio_num * peak:
            worst_ratio_num, worst_ratio_den = e, peak
    score = final * worst_ratio_num // worst_ratio_den
    dd = 1.0 - worst_ratio_num / worst_ratio_den
    return {"score": score / SCALE, "final": final / SCALE, "dd": dd,
            "trades": led.trades, "score_pbtc": score, "final_pbtc": final}


def folds(steps, k=4):
    """Contiguous time folds, each a standalone run (fresh 1 BTC)."""
    n = len(steps)
    size = n // k
    return [steps[i * size:(i + 1) * size if i < k - 1 else n] for i in range(k)]


if __name__ == "__main__":
    steps = quoted_steps()
    print(f"steps={len(steps)} lines={sum(len(s) for s in steps)}")
    for a in ASSETS:
        cs = [c[5] for s in steps for c in s if c[0] == a]
        print(a, "first", cs[0], "last", cs[-1], "chg%", round((cs[-1] / cs[0] - 1) * 100, 2),
              "min", min(cs), "max", max(cs))
