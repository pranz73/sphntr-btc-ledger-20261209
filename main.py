#!/usr/bin/env python3
"""BTC Ledger bot: selective dip-in-uptrend entries with a hard equity guard.

Protocol (agent-fun/btc-ledger/v1): one JSON candle line in on stdin,
exactly one JSON decision line out on stdout, per line, until EOF.

Strategy (see STRATEGY.md): buy an asset only when it dips at least 0.85%
below its 12-candle mean while still above its 40-candle EMA (a pullback
inside an uptrend); exit on recovery to the mean (+0.3%), a 1% trailing
stop, or a trend break below the EMA. At most two positions. A hard
equity guard liquidates everything if equity falls 2% below its peak and
pauses new entries for 24 steps. If no trade has filled by step 170, buy
the strongest asset at 25% so the entry is prize-eligible.

The bot mirrors the ledger exactly (integer pBTC math, next-open fills,
0.3% fee) so its sizing decisions match the harness's accounting.
Deterministic: no randomness, no clock, no network.
"""
import sys, json

SCALE = 10 ** 12
START = 1_000_000_000_000
ASSETS = ("ETH", "SOL", "RAY")

WIN = 12          # mean window for the dip / recovery reference
EMA_SPAN = 40     # trend filter
DIP = 0.0085      # buy when close < mean * (1 - DIP)
TAKE = 0.003      # sell when close >= mean * (1 + TAKE)
TRAIL = 0.01      # trailing stop from position peak close
SIZE = 50         # entry size, percent of total holdings
MAXPOS = 2
FORCE_AT = 170    # step index: guarantee a filled trade from here on
FORCE_SIZE = 25
FORCE_TRAIL = 0.008
GUARD = 0.02      # equity drawdown guard
GUARD_PAUSE = 24  # steps to pause entries after the guard fires
MOM_LOOK = 16     # lookback for the fallback's strongest-asset pick
VOL_K = 1.2       # dip must also exceed VOL_K * 12-step return sigma


def value(q, p):
    return q * p // SCALE


class Bot:
    def __init__(self):
        self.btc = START
        self.pos = {a: 0 for a in ASSETS}
        self.last_close = {}
        self.pending = []            # orders awaiting the next step's opens
        self.trades = 0
        self.closes = {a: [] for a in ASSETS}
        self.ema = {a: None for a in ASSETS}
        self.peak = {}
        self.forced = set()
        self.eq_peak = None
        self.pause_until = -1
        self.step = -1
        self.last_t = None

    # --- ledger mirror -------------------------------------------------
    def equity(self):
        e = self.btc
        for a, q in self.pos.items():
            if q and a in self.last_close:
                e += value(q, self.last_close[a])
        return e

    def apply_fills(self, asset, open_price):
        """Fill pending orders for `asset` at this candle's open (decision order)."""
        rest = []
        for o in self.pending:
            if o[1] != asset:
                rest.append(o)
                continue
            if o[0] == "buy":
                qty = (o[2] * 9970 // 10000) * SCALE // open_price
                if qty > 0:
                    self.btc -= o[2]
                    self.pos[asset] += qty
                    self.trades += 1
            else:
                qty = min(o[2], self.pos[asset])
                if qty > 0:
                    self.btc += value(qty, open_price) * 9970 // 10000
                    self.pos[asset] -= qty
                    self.trades += 1
        self.pending = rest

    def queue(self, action, asset, pct):
        e = self.equity()
        spend = e * pct // 100
        if action == "buy":
            reserved = sum(o[2] for o in self.pending if o[0] == "buy")
            if spend > self.btc - reserved:
                return False
            self.pending.append(("buy", asset, spend, self.step))
            return True
        lc = self.last_close.get(asset, 0)
        if lc <= 0:
            return False
        qty = spend * SCALE // lc
        if qty >= self.pos[asset]:
            qty = self.pos[asset]
        if qty <= 0:
            return False
        self.pending.append(("sell", asset, qty, self.step))
        return True

    # --- strategy ------------------------------------------------------
    def strongest(self):
        best, bm = None, -1e18
        for a in ASSETS:
            c = self.closes[a]
            if len(c) > MOM_LOOK:
                m = c[-1] / c[-1 - MOM_LOOK] - 1.0
                if m > bm:
                    bm, best = m, a
        return best

    def buy_sized(self, asset, price, pct):
        e = self.equity()
        if e * pct // 100 > self.btc:
            pct = int(self.btc * 100 // e) if e else 0
            if pct < 20:
                return None
        if self.queue("buy", asset, pct):
            self.peak[asset] = price
            return {"action": "buy", "pct": pct}
        return None

    def decide(self, asset, price):
        e = self.equity()
        self.eq_peak = e if self.eq_peak is None else max(self.eq_peak, e)
        # hard equity guard
        if self.eq_peak and e < self.eq_peak * (1.0 - GUARD):
            self.pause_until = self.step + GUARD_PAUSE
            if self.pos[asset] > 0:
                self.peak.pop(asset, None)
                self.forced.discard(asset)
                if self.queue("sell", asset, 100):
                    return {"action": "sell", "pct": 100}
            return {"action": "hold"}
        cs = self.closes[asset]
        if self.pos[asset] > 0:
            self.peak[asset] = max(self.peak.get(asset, price), price)
            em = self.ema[asset] if len(cs) >= EMA_SPAN else None
            m = sum(cs[-WIN:]) / WIN if len(cs) >= WIN else price
            trail = FORCE_TRAIL if asset in self.forced else TRAIL
            if price >= m * (1.0 + TAKE) or price < self.peak[asset] * (1.0 - trail) \
                    or (em is not None and price < em):
                self.peak.pop(asset, None)
                self.forced.discard(asset)
                if self.queue("sell", asset, 100):
                    return {"action": "sell", "pct": 100}
            return {"action": "hold"}
        # guaranteed-trade fallback
        if self.trades == 0 and self.step >= FORCE_AT:
            if asset == self.strongest():
                r = self.buy_sized(asset, price, FORCE_SIZE)
                if r:
                    self.forced.add(asset)
                    return r
            return {"action": "hold"}
        if self.step < self.pause_until:
            return {"action": "hold"}
        if len(cs) < EMA_SPAN:
            return {"action": "hold"}
        if sum(1 for x in ASSETS if self.pos[x] > 0) >= MAXPOS:
            return {"action": "hold"}
        em = self.ema[asset]
        m = sum(cs[-WIN:]) / WIN
        if price > em and price < m * (1.0 - DIP):
            # volatility-adaptive selectivity: in noisy stretches a fixed
            # 0.85% dip is just noise, so require the dip to also exceed
            # VOL_K times the recent per-candle return sigma.
            rets = [cs[j] / cs[j - 1] - 1.0 for j in range(len(cs) - 12, len(cs))]
            sigma = (sum(r * r for r in rets) / len(rets)) ** 0.5
            if 1.0 - price / m >= VOL_K * sigma:
                r = self.buy_sized(asset, price, SIZE)
                if r:
                    return r
        return {"action": "hold"}

    # --- protocol ------------------------------------------------------
    def on_line(self, line):
        try:
            d = json.loads(line)
            asset = d["asset"]
            t = d["t"]
            o = int(d["open"]); c = int(d["close"])
        except Exception:
            return {"action": "hold"}
        if asset not in self.pos:
            return {"action": "hold"}
        if t != self.last_t:
            self.step += 1
            self.last_t = t
            # orders whose asset has no candle this step never fill: they were
            # queued last step; drop any still pending for assets not seen
            # by the time a new step starts only when their asset's line
            # arrives -- handled by apply_fills; stale orders for missing
            # assets are dropped at the following step boundary below.
            self._expire_stale()
        self.apply_fills(asset, o)
        self.last_close[asset] = c
        self.closes[asset].append(c)
        k = 2.0 / (EMA_SPAN + 1)
        self.ema[asset] = c if self.ema[asset] is None else self.ema[asset] + k * (c - self.ema[asset])
        return self.decide(asset, c)

    def _expire_stale(self):
        # An order fills at the open of its asset's next candle; if that
        # candle never printed, the order is dead. At step s, drop orders
        # queued before step s-1 (their fill candle was step <= s-1... a
        # queued-at-(s-1) order fills on this step's lines, so it stays).
        self.pending = [o for o in self.pending if o[3] >= self.step - 1]


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        if not line.strip():
            continue
        ans = bot.on_line(line)
        out.write(json.dumps(ans, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
