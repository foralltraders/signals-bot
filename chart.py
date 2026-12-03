"""Chart image for a signal. Own design: candles, EMA20/EMA50, volume with 20-bar average, entry marker."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

BG, FG, GRID = "#0b1220", "#cbd5e1", "#1e293b"
UP, DN = "#22c55e", "#ef4444"


def _ema(v, n):
    k = 2 / (n + 1); o = []
    for i, x in enumerate(v):
        o.append(x if i == 0 else x * k + o[-1] * (1 - k))
    return o


def make_chart(s, cs, path, bars=70):
    """s: signal dict (base, dir, entry, stop, target, tgt, exp). cs: closed candles (dicts t,o,h,l,c,v), last one = signal candle."""
    e20 = _ema([c["c"] for c in cs], 20)[-bars:]; e50 = _ema([c["c"] for c in cs], 50)[-bars:]
    vols = [c["v"] for c in cs]
    vma = [sum(vols[max(0, i - 19):i + 1]) / len(vols[max(0, i - 19):i + 1]) for i in range(len(vols))][-bars:]
    cs = cs[-bars:]; n = len(cs)
    fig, (ax, av) = plt.subplots(2, 1, figsize=(9, 9), dpi=110, gridspec_kw={"height_ratios": [4, 1], "hspace": 0.04}, sharex=True)
    fig.patch.set_facecolor(BG)
    for a in (ax, av):
        a.set_facecolor(BG); a.tick_params(colors=FG, labelsize=8); a.grid(color=GRID, lw=0.6)
        for sp in a.spines.values(): sp.set_color(GRID)
    for i, c in enumerate(cs):
        col = UP if c["c"] >= c["o"] else DN
        ax.plot([i, i], [c["l"], c["h"]], color=col, lw=1)
        ax.add_patch(Rectangle((i - 0.3, min(c["o"], c["c"])), 0.6, max(abs(c["c"] - c["o"]), 1e-12), color=col))
        av.bar(i, c["v"], width=0.7, color=col, alpha=0.8)
    ax.plot(range(n), e20, color="#fbbf24", lw=1.4, label="EMA 20")
    ax.plot(range(n), e50, color="#60a5fa", lw=1.4, label="EMA 50")
    av.plot(range(n), vma, color="#f8fafc", lw=1.2, label="Vol avg 20")
    long_ = s["dir"] == "long"; ecol = UP if long_ else DN
    x0 = n - 1; ent = s["entry"]
    ax.axhline(ent, color=ecol, lw=1.4)
    ax.scatter([x0], [cs[-1]["l"] if long_ else cs[-1]["h"]], marker="^" if long_ else "v", s=220, color=ecol, edgecolor="white", zorder=5)
    xr = n + 11
    ax.set_xlim(-1, xr)
    ax.text(n + 0.3, ent, f" ENTRY {ent:g}", color=ecol, fontsize=10, fontweight="bold", va="bottom")
    ax.text(n + 0.3, s["stop"], f" STOP (optional) {s['stop']:g}", color="#f87171", fontsize=8, va="center")
    ax.text(n + 0.3, s["target"], f" TARGET {s['tgt']}R (optional) {s['target']:g}", color="#4ade80", fontsize=8, va="center")
    ax.axhline(s["stop"], color="#f87171", lw=0.9, ls="--", alpha=0.7)
    ax.axhline(s["target"], color="#4ade80", lw=0.9, ls="--", alpha=0.7)
    lo = min(min(c["l"] for c in cs), s["stop"], s["target"]); hi = max(max(c["h"] for c in cs), s["stop"], s["target"]); pad = (hi - lo) * 0.05
    ax.set_ylim(lo - pad, hi + pad)
    tag = "INFO ONLY (bearish setup)" if not long_ else ("EXPERIMENTAL" if s.get("exp") else "LONG")
    ax.set_title(f"{s['base']}/USDT  4h   |   {tag}", color="#f8fafc", fontsize=14, loc="left", fontweight="bold")
    ax.legend(loc="upper left", facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=8)
    av.legend(loc="upper left", facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=8)
    ax.tick_params(labelbottom=False); av.set_xticks([])
    fig.text(0.5, 0.5, "ForAllTraders", color="white", alpha=0.05, fontsize=48, ha="center", va="center", rotation=20)
    fig.text(0.99, 0.005, "Educational only, not financial advice", color="#64748b", fontsize=7, ha="right")
    fig.savefig(path, facecolor=BG, bbox_inches="tight"); plt.close(fig)
