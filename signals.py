"""ForAllTraders signal bot. Educational only, not financial advice.
Rules (4h candles, top 30 USDT pairs by 24h volume, Binance public data):
 1) break40: close breaks the 40-bar high (or low) in the direction of the daily trend (EMA20/EMA50). Stop 2 ATR, target 2R.
 2) bv (experimental): close above the 40-bar high, volume >= 3x the 20-bar average, green candle. Stop 2 ATR, target 3R. Long only.
Env: BOT_TOKEN, CHAT_ID (needed to send), DRY_RUN=1 to print only."""
import json, os, re, sys, time, urllib.request, urllib.parse

API = os.environ.get("BINANCE_API", "https://data-api.binance.vision/api/v3")
BAD = re.compile(r"(UP|DOWN|BULL|BEAR)USDT$")
STABLE = re.compile(r"^(USDC|FDUSD|TUSD|USDP|DAI|EUR|EURI|AEUR|USD1|BUSD|UST|USDE|XUSD|PAXG|U|RLUSD|USDT)USDT$")
TOKENIZED = re.compile(r"^(WBTC|WBETH|BFUSD|SUSDE|GRAM|SOXLB|SOXSB|SNXXB|SNDKB|INTCB|ANTB|XAUT|NVDAB|TSLAB|AAPLB|MSTRB|COINB|CRCLB|HOODB|AMZNB|GOOGLB|METAB|MSFTB|MUB|MARSCOIN|SPCXB|RWUSD)USDT$")
STATE = "sent.json"


def get(path):
    for i in range(4):
        try:
            with urllib.request.urlopen(API + path, timeout=25) as r:
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(2)
    raise err


def candles(sym, itv, limit):
    rows = get(f"/klines?symbol={sym}&interval={itv}&limit={limit}")
    now = time.time() * 1000
    return [dict(t=r[0], o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]), v=float(r[5]), ct=r[6]) for r in rows if r[6] < now]


def ema(v, n):
    k = 2 / (n + 1); out = []
    for i, x in enumerate(v):
        out.append(x if i == 0 else x * k + out[-1] * (1 - k))
    return out


def atr(cs, n=14):
    tr = [cs[0]["h"] - cs[0]["l"]] + [max(c["h"] - c["l"], abs(c["h"] - cs[i]["c"]), abs(c["l"] - cs[i]["c"])) for i, c in enumerate(cs[1:])]
    out = [float("nan")] * len(cs)
    if len(cs) <= n:
        return out
    out[n] = sum(tr[1:n + 1]) / n
    for i in range(n + 1, len(cs)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def trend_at(daily, time_ms):
    c = [d["c"] for d in daily]; e20 = ema(c, 20); e50 = ema(c, 50)
    idx = -1
    for i, d in enumerate(daily):
        if d["ct"] < time_ms:
            idx = i
    if idx < 50:
        return 0
    if c[idx] > e50[idx] and e20[idx] > e50[idx]:
        return 1
    if c[idx] < e50[idx] and e20[idx] < e50[idx]:
        return -1
    return 0


def fmt(p):
    if p >= 100: return f"{p:,.2f}"
    if p >= 1: return f"{p:.4f}"
    if p >= 0.01: return f"{p:.5f}"
    return f"{p:.8f}".rstrip("0")


def scan():
    tick = get("/ticker/24hr")
    syms = [t for t in tick if t["symbol"].endswith("USDT") and not BAD.search(t["symbol"]) and not STABLE.search(t["symbol"]) and not TOKENIZED.search(t["symbol"])]
    syms.sort(key=lambda t: -float(t["quoteVolume"]))
    out = []
    for t in syms[:30]:
        s = t["symbol"]
        try:
            c4 = candles(s, "4h", 200); d = candles(s, "1d", 200)
        except Exception as e:
            print("skip", s, e, file=sys.stderr); continue
        if len(c4) < 120 or len(d) < 60:
            continue
        a = atr(c4); n = len(c4) - 1; c = c4[n]
        if not a[n] == a[n]:
            continue
        hh = max(x["h"] for x in c4[n - 40:n]); ll = min(x["l"] for x in c4[n - 40:n])
        hhp = max(x["h"] for x in c4[n - 41:n - 1]); llp = min(x["l"] for x in c4[n - 41:n - 1])
        tr = trend_at(d, c["ct"])
        vm = sum(x["v"] for x in c4[n - 20:n]) / 20
        base = s[:-4]
        sigs = []
        if c["c"] > hh and c4[n - 1]["c"] <= hhp and tr == 1:
            sigs.append(("break40", "long", 2, False))
        elif c["c"] < ll and c4[n - 1]["c"] >= llp and tr == -1:
            sigs.append(("break40", "short", 2, False))
        if vm > 0 and c["c"] > hh and c["v"] >= 3 * vm and c["c"] > c["o"]:
            sigs.append(("bv", "long", 3, True))
        if tr == 1 and c["c"] <= hh and hh - c["c"] <= 0.5 * a[n] and vm > 0 and c["v"] > 1.2 * vm:
            out.append(dict(key=f"{s}|pre|{hh}", base=base, strat="pre", dir="pre", exp=False, entry=c["c"], level=hh, volx=c["v"] / vm))
        for strat, dr, tgt, exp in sigs:
            sg = 1 if dr == "long" else -1; risk = 2 * a[n]
            out.append(dict(key=f"{s}|{strat}|{c['t']}", base=base, strat=strat, dir=dr, exp=exp, entry=c["c"], stop=c["c"] - sg * risk, target=c["c"] + sg * tgt * risk, tgt=tgt, volx=c["v"] / vm if vm else 0))
    return out


def block(s):
    if s["dir"] == "pre":
        return f"👀 EARLY ALERT (not an entry) | {s['base']}/USDT\nPrice is near the 40-candle high (4h), daily trend is up, volume {s['volx']:.1f}x\nLevel to watch: {fmt(s['level'])} | Current price: {fmt(s['entry'])}"
    side = "LONG" if s["dir"] == "long" else "BEARISH SETUP (info only)"
    name = "Breakout 40" if s["strat"] == "break40" else "Breakout + Volume (experimental)"
    t = f"{s['base']}/USDT | {side} | {name}\nEntry: {fmt(s['entry'])}\nOptional: Stop {fmt(s['stop'])} | Target ({s['tgt']}R) {fmt(s['target'])}"
    if s["strat"] == "bv":
        t += f"\nVolume {s['volx']:.1f}x"
    return t


def foot(s):
    if s["dir"] == "pre":
        return "Watch only, not an entry signal. Wait for a 4h candle to close above the level. About half of these break out within two candles, the rest do not. Educational only, not financial advice. Trading is risky."
    if s["strat"] == "bv":
        return "Experimental: did not hold up in testing, no promise of profit. Stop and target are optional. Educational only, not financial advice. Trading is risky."
    return "Breakout 40: historical test about +0.20R per trade, a small edge and not guaranteed. Stop and target are optional. Educational only, not financial advice. Trading is risky."


def messages(sigs):
    longs = [s for s in sigs if s["dir"] == "long"]; shorts = [s for s in sigs if s["dir"] == "short"]; pres = [s for s in sigs if s["dir"] == "pre"]
    return [(s, block(s) + "\n\n" + foot(s)) for s in longs + shorts + pres]


def send(text):
    tok, chat = os.environ["BOT_TOKEN"], os.environ["CHAT_ID"]
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=25) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        print("Telegram error:", e.code, e.read().decode()[:300])
        raise SystemExit(1)


def send_photo(path, caption):
    tok, chat = os.environ["BOT_TOKEN"], os.environ["CHAT_ID"]
    b = "----fat" + str(int(time.time() * 1000))
    def part(n, v): return (f"--{b}\r\nContent-Disposition: form-data; name=\"{n}\"\r\n\r\n{v}\r\n").encode()
    body = part("chat_id", chat) + part("caption", caption) + f"--{b}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"signal.png\"\r\nContent-Type: image/png\r\n\r\n".encode() + open(path, "rb").read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendPhoto", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        print("Telegram photo error:", e.code, e.read().decode()[:300])
        return None


def main():
    dry = os.environ.get("DRY_RUN") == "1"
    sent = json.load(open(STATE)) if os.path.exists(STATE) else []
    sigs = scan()
    print(f"signals found: {len(sigs)}; already sent: {len(sent)}")
    new = [s for s in sigs if s["key"] not in sent]
    for sg, m in messages(new):
        if dry:
            print("--- DRY RUN ---\n" + m)
            if os.environ.get("CHARTS") == "1" and sg["dir"] != "pre":
                try:
                    import chart
                    chart.make_chart(sg, candles(sg["base"] + "USDT", "4h", 150), "/tmp/sig.png")
                    print("chart ok", os.path.getsize("/tmp/sig.png"), "bytes")
                except Exception as ex:
                    print("chart failed:", repr(ex)[:200])
            continue
        ok = False
        if os.environ.get("CHARTS") == "1" and sg["dir"] != "pre":
            try:
                import chart
                p = "/tmp/sig.png"
                chart.make_chart(sg, candles(sg["base"] + "USDT", "4h", 150), p)
                ok = bool(send_photo(p, m))
            except Exception as ex:
                print("chart failed:", repr(ex)[:200])
        if not ok:
            send(m)
        sent.append(sg["key"])
        json.dump(sent[-500:], open(STATE, "w"))
        try:
            lt = json.load(open("latest.json")) if os.path.exists("latest.json") else []
            lt.append({"t": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "text": m})
            json.dump(lt[-8:], open("latest.json", "w"), ensure_ascii=False)
        except Exception as ex:
            print("latest.json failed:", repr(ex)[:100])
        time.sleep(4)


if __name__ == "__main__":
    main()
