#!/usr/bin/env python3
"""Backtest the shipped bot (main.py) as a subprocess over the practice
window, scoring with the exact ledger in sim.py. Also runs the 4 time
folds, 3 overlapping 144-step windows, and a mirrored (downtrend) stress.
Usage: KIT=<kit dir> python3 backtest.py [--twice]
"""
import json, subprocess, sys, time
from sim import quoted_steps, folds, Ledger, SCALE, START


def bot_lines(steps):
    lines = []
    for step in steps:
        for (a, t, o, h, l, c) in step:
            lines.append(json.dumps(
                {"asset": a, "t": t, "open": str(o), "high": str(h),
                 "low": str(l), "close": str(c), "volume": "0"},
                separators=(",", ":")))
    return lines


def run_bot(steps):
    lines = bot_lines(steps)
    t0 = time.time()
    p = subprocess.run([sys.executable, "main.py"], input="\n".join(lines) + "\n",
                       capture_output=True, text=True, timeout=120)
    dt = time.time() - t0
    assert p.returncode == 0, p.stderr[-2000:]
    answers = [json.loads(x) for x in p.stdout.strip().split("\n")]
    assert len(answers) == len(lines), (len(answers), len(lines))
    led = Ledger()
    curve = [START]
    k = 0
    for step in steps:
        opens = {c[0]: c[2] for c in step}
        led.fill_pending(opens)
        for (a, t, o, h, l, c) in step:
            led.last_close[a] = c
            ans = answers[k]; k += 1
            led.decide(a, ans.get("action", "hold"), ans.get("pct"))
        curve.append(led.equity())
    final = led.finalize()
    curve.append(final)
    peak = curve[0]; wn, wd = curve[0], curve[0]
    for e in curve:
        peak = max(peak, e)
        if e * wd < wn * peak:
            wn, wd = e, peak
    score = final * wn // wd
    return {"score": score / SCALE, "final": final / SCALE,
            "dd": 1.0 - wn / wd, "trades": led.trades, "secs": dt,
            "answers": answers}


def mirrored(steps):
    first = {}
    out = []
    for step in steps:
        ns = []
        for (a, t, o, h, l, c) in step:
            f = first.setdefault(a, c)
            ns.append((a, t, 2 * f - o, 2 * f - l, 2 * f - h, 2 * f - c))
        out.append(ns)
    return out


def fmt(label, r):
    return (f"{label:28s} score={r['score']:.6f} final={r['final']:.6f} "
            f"dd={r['dd']*100:.3f}% trades={r['trades']} ({r['secs']:.2f}s)")


if __name__ == "__main__":
    steps = quoted_steps()
    full = run_bot(steps)
    print(fmt("full 288", full))
    for i, f in enumerate(folds(steps, 4)):
        print(fmt(f"fold {i+1} (72)", run_bot(f)))
    for i, w in enumerate([steps[0:144], steps[72:216], steps[144:288]]):
        print(fmt(f"window144 #{i+1}", run_bot(w)))
    print(fmt("mirrored downtrend", run_bot(mirrored(steps))))
    if "--twice" in sys.argv:
        again = run_bot(steps)
        same = again["answers"] == full["answers"]
        print("determinism (two runs identical):", same)
        assert same
