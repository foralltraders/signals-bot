"""Branded chart image for a signal. Own design: glow candles, EMA20/EMA50, volume + 20-bar average, entry marker, repeated brand stamps."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
import numpy as np
from matplotlib.patches import Rectangle, Circle, Polygon

BRAND, HANDLE = "FOR ALL TRADERS", "@FATSIGNALBOT"
FG, GRID = "#cbd5e1", "#1a2740"
UP, DN, GOLD, BLUE = "#22e07a", "#ff4d5e", "#fbbf24", "#60a5fa"


def _ema(v, n):
    k = 2 / (n + 1); o = []
    for i, x in enumerate(v):
        o.append(x if i == 0 else x * k + o[-1] * (1 - k))
    return o


def _glow(lw, color, base=0.0):
    return [pe.Stroke(linewidth=lw * 4, foreground=color, alpha=0.10), pe.Stroke(linewidth=lw * 2.2, foreground=color, alpha=0.18), pe.Normal()]


def _logo(fig, cx, cy, r, alpha):
    """Round badge with a rising arrow, in figure coordinates (cx, cy, r in 0-1 units of figure width)."""
    ax = fig.add_axes([cx - r, cy - r * fig.get_figwidth() / fig.get_figheight(), 2 * r, 2 * r * fig.get_figwidth() / fig.get_figheight()], zorder=20)
    ax.set_xlim(-1, 1); ax.set_ylim(-1, 1); ax.axis("off"); ax.set_aspect("equal")
    ax.add_patch(Circle((0, 0), 0.95, fc="#0b1a30", ec=GOLD, lw=2, alpha=alpha))
    ax.add_patch(Polygon([[-0.55, -0.35], [-0.15, 0.05], [0.05, -0.15], [0.45, 0.35]], closed=False, fill=False, ec=UP, lw=3, alpha=alpha))
    ax.add_patch(Polygon([[0.25, 0.42], [0.6, 0.45], [0.55, 0.1]], fc=UP, ec=UP, alpha=alpha))
    ax.text(0, -0.68, "FAT", color=GOLD, fontsize=7, fontweight="bold", ha="center", va="center", alpha=alpha)


def _f(p, ref):
    if ref >= 100: return f"{p:,.2f}"
    if ref >= 1: return f"{p:.4f}"
    if ref >= 0.01: return f"{p:.5f}"
    return f"{p:.8f}"


def make_chart(s, cs, path, bars=70):
    """s: signal dict (base, dir, entry, stop, target, tgt, exp). cs: closed candles (dicts t,o,h,l,c,v), last = signal candle."""
    closes = [c["c"] for c in cs]
    e20 = _ema(closes, 20)[-bars:]; e50 = _ema(closes, 50)[-bars:]
    vols = [c["v"] for c in cs]
    vma = [sum(vols[max(0, i - 19):i + 1]) / len(vols[max(0, i - 19):i + 1]) for i in range(len(vols))][-bars:]
    cs = cs[-bars:]; n = len(cs)
    W, H = 9, 9.6
    fig = plt.figure(figsize=(W, H), dpi=120)
    # gradient background
    bg = fig.add_axes([0, 0, 1, 1], zorder=0); bg.axis("off")
    g = np.linspace(0, 1, 256).reshape(-1, 1)
    bg.imshow(g, aspect="auto", cmap=matplotlib.colors.LinearSegmentedColormap.from_list("b", ["#0a1424", "#060b16"]), extent=[0, 1, 0, 1])
    ax = fig.add_axes([0.05, 0.28, 0.90, 0.60], zorder=2); av = fig.add_axes([0.05, 0.08, 0.90, 0.19], zorder=2, sharex=ax)
    for a in (ax, av):
        a.patch.set_alpha(0); a.tick_params(colors=FG, labelsize=8); a.grid(color=GRID, lw=0.6)
        for sp in a.spines.values(): sp.set_color(GRID)
    for i, c in enumerate(cs):
        col = UP if c["c"] >= c["o"] else DN
        ax.plot([i, i], [c["l"], c["h"]], color=col, lw=1, path_effects=_glow(1, col))
        ax.add_patch(Rectangle((i - 0.3, min(c["o"], c["c"])), 0.6, max(abs(c["c"] - c["o"]), 1e-12), color=col, path_effects=_glow(1.5, col)))
        av.bar(i, c["v"], width=0.7, color=col, alpha=0.75)
    ax.plot(range(n), e20, color=GOLD, lw=1.6, label="EMA 20", path_effects=_glow(1.6, GOLD))
    ax.plot(range(n), e50, color=BLUE, lw=1.6, label="EMA 50", path_effects=_glow(1.6, BLUE))
    av.plot(range(n), vma, color="#f8fafc", lw=1.3, label="Volume avg 20")
    long_ = s["dir"] == "long"; ecol = UP if long_ else DN
    ent = s["entry"]; x0 = n - 1
    ax.scatter([x0], [cs[-1]["l"] if long_ else cs[-1]["h"]], marker="^" if long_ else "v", s=260, color=ecol, edgecolor="white", zorder=6, linewidths=1.2)
    ax.set_xlim(-1, n + 17)
    if s.get("info"):
        ax.axhline(s["level"], color=DN, lw=1.2, ls="--", alpha=0.8, path_effects=_glow(1.2, DN))
        ax.text(n + 0.3, s["level"], f" 40-BAR LOW {_f(s['level'], ent)}", color="#ff8a95", fontsize=9, fontweight="bold", va="bottom", path_effects=[pe.withStroke(linewidth=3, foreground="#060b16")])
        ax.text(n + 0.3, ent, f" CLOSE {_f(ent, ent)}", color=ecol, fontsize=9, fontweight="bold", va="top", path_effects=[pe.withStroke(linewidth=3, foreground="#060b16")])
        lo = min(c["l"] for c in cs); hi = max(c["h"] for c in cs); pad = (hi - lo) * 0.05
        ax.set_ylim(lo - pad, hi + pad)
    else:
        ax.axhline(ent, color=ecol, lw=1.6, path_effects=_glow(1.6, ecol))
        if s.get("lim"):
            ax.text(n + 0.3, ent, f" LIMIT ORDER\n {_f(ent, ent)}", color=ecol, fontsize=9, fontweight="bold", va="top" if long_ else "bottom", path_effects=[pe.withStroke(linewidth=3, foreground="#060b16")])
        else:
            ax.axhspan(s["zlo"], s["zhi"], color=ecol, alpha=0.18, zorder=1)
            ax.text(n + 0.3, s["zhi"] if long_ else s["zlo"], f" ENTRY ZONE\n {_f(s['zlo'], ent)} - {_f(s['zhi'], ent)}", color=ecol, fontsize=9, fontweight="bold", va="bottom" if long_ else "top", path_effects=[pe.withStroke(linewidth=3, foreground="#060b16")])
        ax.text(n + 0.3, s["stop"], f" STOP {_f(s['stop'], ent)}", color="#ff8a95", fontsize=8, va="center")
        ax.text(n + 0.3, s["tp1"], f" TP1 {_f(s['tp1'], ent)}", color="#6ee7a0", fontsize=8, va="center")
        ax.text(n + 0.3, s["tp2"], f" TP2 {_f(s['tp2'], ent)}", color="#6ee7a0", fontsize=8, va="center")
        if s.get("tp3"): ax.text(n + 0.3, s["tp3"], f" TP3 {_f(s['tp3'], ent)}", color="#6ee7a0", fontsize=8, va="center")
        ax.axhline(s["stop"], color=DN, lw=0.9, ls="--", alpha=0.6)
        for k in ("tp1", "tp2", "tp3"):
            if s.get(k): ax.axhline(s[k], color=UP, lw=0.9, ls="--", alpha=0.6)
        ext = [s["stop"], s["tp1"], s["tp2"]] + ([s["tp3"]] if s.get("tp3") else [])
        lo = min(min(c["l"] for c in cs), *ext); hi = max(max(c["h"] for c in cs), *ext); pad = (hi - lo) * 0.05
        ax.set_ylim(lo - pad, hi + pad)
    ax.tick_params(labelbottom=False); av.set_xticks([])
    ax.legend(loc="upper left", facecolor="#0a1424", edgecolor=GRID, labelcolor=FG, fontsize=8)
    av.legend(loc="upper left", facecolor="#0a1424", edgecolor=GRID, labelcolor=FG, fontsize=8)
    tag = "LONG" if long_ else "SHORT"
    fig.text(0.05, 0.935, f"{s['base']}/USDT  ·  4H", color="#f8fafc", fontsize=19, fontweight="bold", path_effects=_glow(2, "#60a5fa"))
    fig.text(0.05, 0.905, tag, color=ecol, fontsize=11, fontweight="bold")
    fig.text(0.95, 0.935, BRAND, color=GOLD, fontsize=13, fontweight="bold", ha="right")
    fig.text(0.95, 0.905, HANDLE, color="#e2e8f0", fontsize=11, ha="right")
    # brand stamps: logo top-left of header, corner of chart, volume panel, plus diagonal tiled text across the chart
    _logo(fig, 0.60, 0.925, 0.032, 0.95)
    _logo(fig, 0.10, 0.50, 0.05, 0.14)
    _logo(fig, 0.50, 0.62, 0.06, 0.10)
    _logo(fig, 0.82, 0.40, 0.05, 0.14)
    _logo(fig, 0.90, 0.17, 0.03, 0.40)
    for (x, y) in [(0.22, 0.70), (0.62, 0.45), (0.30, 0.36), (0.74, 0.74), (0.50, 0.18)]:
        fig.text(x, y, f"{BRAND}  {HANDLE}", color="white", alpha=0.07, fontsize=17, fontweight="bold", ha="center", va="center", rotation=22, zorder=10)
    fig.text(0.5, 0.025, f"{BRAND}   |   {HANDLE}   |   t.me/FATSIGNALBOT", color=GOLD, fontsize=10, fontweight="bold", ha="center")
    fig.text(0.5, 0.005, "Do not reuse without permission.", color="#64748b", fontsize=7, ha="center")
    fig.savefig(path, dpi=120); plt.close(fig)
