"""ForAllTraders signal bot. Educational only, not financial advice.
Rules (4h candles, top 100 USDT pairs by 24h volume, Binance public data):
 1) break40: close breaks the 40-bar high (or low) in the direction of the daily trend (EMA20/EMA50). Stop 1.5 ATR, TP3 = 2R.
 2) bv (experimental): close above the 40-bar high, volume >= 3x the 20-bar average, green candle. Stop 1.5 ATR. Long only.
Management (all signals): TP1 = 0.5R (40% off, stop moves to entry), TP2 = 1R (30% off), TP3 = 2R (last 30%). Follow-ups are threaded replies (TP1 hit / TP2 hit / TP3 hit / Stopped), tracked in open.json.
Env: TRACK_ONLY=1 to skip the scan and only check open signals. BOT_TOKEN, CHAT_ID (needed to send), DRY_RUN=1 to print only."""
import json, os, re, sys, time, urllib.request, urllib.parse

API = os.environ.get("BINANCE_API", "https://data-api.binance.vision/api/v3")
BAD = re.compile(r"(UP|DOWN|BULL|BEAR)USDT$")
STABLE = re.compile(r"^(USDC|FDUSD|TUSD|USDP|DAI|EUR|EURI|AEUR|USD1|BUSD|UST|USDE|XUSD|PAXG|U|RLUSD|USDT)USDT$")
TOKENIZED = re.compile(r"^(WBTC|WBETH|BFUSD|SUSDE|GRAM|SOXLB|SOXSB|SNXXB|SNDKB|INTCB|ANTB|XAUT|NVDAB|TSLAB|AAPLB|MSTRB|COINB|CRCLB|HOODB|AMZNB|GOOGLB|METAB|MSFTB|MUB|MARSCOIN|SPCXB|RWUSD)USDT$")
STOCKB = re.compile(r"^[A-Z0-9]{3,}BUSDT$")   # tokenized stocks/ETFs on Binance end in B (QQQB, TQQQB, NBISB...)
ASCII_ONLY = re.compile(r"^[A-Z0-9]+USDT$")
N_COINS = 100
STATE = "sent.json"
OPEN = "open.json"
HOLD_H = 96
MAX_SHORTS = 1000
ZONE_R = 0.25   # entry zone depth in R (R = 1.5 ATR; top of the zone is half way to TP1); signal is skipped if price is beyond the zone or more than 0.5R the other way
LIMIT_MODE = True   # True = break40 signals are limit orders at the broken level (set live only on Joseph's OK)
ENTRY_LIM_H = 24   # limit orders (break40): hours the limit stays open before it is cancelled
TEST_CHAT = os.environ.get("TEST_CHAT")   # set = sample mode: one newest historical signal sent there only (marked TEST), no push, no state
ENTRY_H = 4     # hours after the signal candle closes until the entry window is closed (Expired follow-up)
BACK_R = 0.5


def get(path):
    for i in range(4):
        try:
            with urllib.request.urlopen(API + path, timeout=25) as r:
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(2)
    raise err


OKX_API = "https://www.okx.com/api/v5"
USE_OKX = os.environ.get("USE_OKX", "1") == "1"   # futures prices (OKX USDT swaps); falls back to Binance spot if OKX is unreachable
VOL_FLOOR = float(os.environ.get("VOL_FLOOR", "5000000"))   # min 24h quote volume (USDT) for a new signal
OKX_SYMS = None   # BASEUSDT -> OKX instId, loaded once
OKX_CAT = None   # BASEUSDT -> OKX instCategory ("1" crypto, "3" equity/ETF perp, "4" commodity perp)
OKX_BAR = {"4h": ("4H", 14400000), "1h": ("1H", 3600000), "1d": ("1Dutc", 86400000)}


def okx_get(path):
    err = None
    for i in range(4):
        try:
            req = urllib.request.Request(OKX_API + path, headers={"User-Agent": "Mozilla/5.0 signals-bot"})
            with urllib.request.urlopen(req, timeout=25) as r:
                j = json.load(r)
            if j.get("code") == "0":
                return j["data"]
            err = Exception("okx code " + str(j.get("code")))
        except Exception as e:
            err = e
        time.sleep(1.5 + i)
    raise err


def okx_syms():
    global OKX_SYMS, OKX_CAT, USE_OKX
    if OKX_SYMS is None:
        OKX_SYMS = {}
        if USE_OKX:
            try:
                ins = okx_get("/public/instruments?instType=SWAP")
                OKX_SYMS = {i["instId"].split("-")[0] + "USDT": i["instId"] for i in ins if i.get("settleCcy") == "USDT" and i.get("state") == "live"}
                OKX_CAT = {i["instId"].split("-")[0] + "USDT": i.get("instCategory", "") for i in ins if i.get("settleCcy") == "USDT" and i.get("state") == "live"}
            except Exception as e:
                print("OKX unavailable, using Binance spot:", repr(e)[:80], file=sys.stderr)
        if not OKX_SYMS:
            USE_OKX = False
    return OKX_SYMS


def candles(sym, itv, limit):
    now = time.time() * 1000
    if USE_OKX and sym in okx_syms():
        try:
            bar, ms = OKX_BAR[itv]
            rows = okx_get(f"/market/candles?instId={OKX_SYMS[sym]}&bar={bar}&limit={min(limit, 300)}")
            out = [dict(t=int(r[0]), o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]), v=float(r[6]), qv=float(r[7]), ct=int(r[0]) + ms - 1) for r in reversed(rows) if r[8] == "1"]
            return [x for x in out if x["ct"] < now]
        except Exception as e:
            print("okx candles failed", sym, repr(e)[:80], file=sys.stderr)
    rows = get(f"/klines?symbol={sym}&interval={itv}&limit={limit}")
    return [dict(t=r[0], o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]), v=float(r[5]), qv=float(r[7]), ct=r[6]) for r in rows if r[6] < now]


def last_price(base):
    sym = base + "USDT"
    if USE_OKX and sym in okx_syms():
        try:
            return float(okx_get(f"/market/ticker?instId={OKX_SYMS[sym]}")[0]["last"])
        except Exception as e:
            print("okx price failed", sym, repr(e)[:80], file=sys.stderr)
    return float(get(f"/ticker/price?symbol={sym}")["price"])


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


def fmt(p, ref=None):
    r = p if ref is None else ref
    if r >= 100: return f"{p:,.2f}"
    if r >= 1: return f"{p:.4f}"
    if r >= 0.01: return f"{p:.5f}"
    return f"{p:.8f}" if ref is not None else f"{p:.8f}".rstrip("0")


BIN_FUT = None


def bin_futures():
    """Symbols that trade on Binance USDT-M futures (from the public data archive listing). Empty set if the listing fails."""
    global BIN_FUT
    if BIN_FUT is None:
        BIN_FUT = set(); marker = ""
        try:
            while True:
                url = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix=data/futures/um/daily/klines/&max-keys=1000" + marker
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 signals-bot"}), timeout=25) as r:
                    x = r.read().decode()
                BIN_FUT |= set(re.findall(r"<Prefix>data/futures/um/daily/klines/([A-Z0-9]+USDT)/</Prefix>", x))
                m = re.search(r"<NextMarker>([^<]+)", x)
                if "<IsTruncated>true" in x and m:
                    marker = "&marker=" + m.group(1)
                else:
                    break
        except Exception as e:
            print("binance futures list failed:", repr(e)[:80], file=sys.stderr); BIN_FUT = set()
    return BIN_FUT


SPOT = None
NONCRYPTO = re.compile(r"^(SPY|QQQ|TQQQ|SQQQ|GOOGL|GOOG|TSM|AMD|INTC|NBIS|SNDK|XAG|XAU|KORU|CL|SHELL|UVXY|EWY|SAMSUNG|NVDA|TSLA|AAPL|MSTR|MSFT|AMZN|META|COIN|HOOD|CRCL|PLTR|GOLD|SLV|USO)USDT$")   # known equity/commodity perp underlyings (backstop only)


def bin_spot():
    """Symbols on Binance SPOT (public archive listing). Crypto-only by construction: equity/commodity perps are never spot-listed. Returns None if the listing fails."""
    global SPOT
    if SPOT is None:
        out = set(); marker = ""
        try:
            while True:
                url = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix=data/spot/daily/klines/&max-keys=1000" + marker
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 signals-bot"}), timeout=25) as r:
                    x = r.read().decode()
                out |= set(re.findall(r"<Prefix>data/spot/daily/klines/([A-Z0-9]+USDT)/</Prefix>", x))
                m = re.search(r"<NextMarker>([^<]+)", x)
                if "<IsTruncated>true" in x and m:
                    marker = "&marker=" + m.group(1)
                else:
                    break
        except Exception as e:
            print("binance spot list failed:", repr(e)[:80], file=sys.stderr); return None
        SPOT = out
    return SPOT


def classify(sym):
    """True = verified crypto, False = verified non-crypto, None = unknown (classification data unavailable). Publication requires True. Sources: OKX's own instrument category (1 = crypto; 3 = equity/ETF perp, 4 = commodity perp) when the symbol has an OKX swap - catches any future non-crypto listing without a ticker list; otherwise the Binance spot listing (crypto-only by construction) covers spot-tracked symbols. NONCRYPTO is only a deterministic backstop."""
    if NONCRYPTO.search(sym):
        return False
    okx_syms()   # loads the OKX maps once; empty on failure
    if OKX_CAT:
        cat = OKX_CAT.get(sym)
        if cat:
            return cat == "1"
    sp = bin_spot()
    if sp is None:
        return None
    return sym in sp


def universe():
    """List of dicts {symbol, quoteVolume}. OKX USDT swaps with a loose volume pre-filter; Binance spot top-N as fallback."""
    ok = lambda x: not BAD.search(x) and not STABLE.search(x) and not TOKENIZED.search(x) and not STOCKB.search(x) and ASCII_ONLY.search(x)
    if USE_OKX and okx_syms():
        try:
            tk = okx_get("/market/tickers?instType=SWAP")
            out = []
            for t in tk:
                sym = t["instId"].split("-")[0] + "USDT"
                if t["instId"] == okx_syms().get(sym) and ok(sym) and sym in bin_futures() and classify(sym) is True:
                    qv = float(t.get("volCcy24h") or 0) * float(t.get("last") or 0)
                    if qv >= 0.5 * VOL_FLOOR:
                        out.append(dict(symbol=sym, quoteVolume=qv))
            if len(out) >= 50:
                out.sort(key=lambda t: -t["quoteVolume"])
                return out
        except Exception as e:
            print("okx tickers failed, using Binance spot:", repr(e)[:80], file=sys.stderr)
        globals()["USE_OKX"] = False
    tick = get("/ticker/24hr")
    syms = [t for t in tick if t["symbol"].endswith("USDT") and ok(t["symbol"])]
    syms.sort(key=lambda t: -float(t["quoteVolume"]))
    return syms[:N_COINS]


def scan(backs=(0,)):
    syms = universe()
    out = []
    for t in syms:
        s = t["symbol"]
        try:
            c4f = candles(s, "4h", 200); d = candles(s, "1d", 200)
        except Exception as e:
            print("skip", s, e, file=sys.stderr); continue
        if len(c4f) < 120 or len(d) < 60:
            continue
        for b in backs:
            c4 = c4f[:len(c4f) - b]
            if len(c4) < 120:
                continue
            a = atr(c4); n = len(c4) - 1; c = c4[n]
            if not a[n] == a[n]:
                continue
            hh = max(x["h"] for x in c4[n - 40:n]); ll = min(x["l"] for x in c4[n - 40:n])
            hhp = max(x["h"] for x in c4[n - 41:n - 1]); llp = min(x["l"] for x in c4[n - 41:n - 1])
            tr = trend_at(d, c["ct"])
            vm = sum(x["v"] for x in c4[n - 20:n]) / 20
            v24 = sum(x["qv"] for x in c4[n - 5:n + 1])
            if v24 < VOL_FLOOR:
                continue
            base = s[:-4]
            sigs = []
            if c["c"] > hh and c4[n - 1]["c"] <= hhp and tr == 1:
                sigs.append(("break40", "long", 2, False))
            elif c["c"] < ll and c4[n - 1]["c"] >= llp and tr == -1:
                sigs.append(("break40", "short", 2, False))
            if vm > 0 and c["c"] > hh and c["v"] >= 3 * vm and c["c"] > c["o"]:
                sigs.append(("bv", "long", 3, True))
            # WATCH ("pre") alerts disabled (Joseph: no WATCH alerts).
            for strat, dr, tgt, exp in sigs:
                sg = 1 if dr == "long" else -1; risk = 1.5 * a[n]
                lim = strat == "break40" and (LIMIT_MODE or bool(TEST_CHAT)); E = (hh if sg == 1 else ll) if lim else c["c"]; ZR = 0 if lim else ZONE_R
                out.append(dict(key=f"{s}|{strat}|{c['t']}", base=base, strat=strat, dir=dr, exp=exp, entry=E, stop=E - sg * risk, tp1=E + sg * 0.5 * risk, tp2=E + sg * risk, tp3=E + sg * 2 * risk, lim=lim, ct=c["ct"], info=False, level=(ll if dr == "short" else hh), zlo=(E if sg == 1 else E - ZR * risk), zhi=(E + ZR * risk if sg == 1 else E), volx=c["v"] / vm if vm else 0, qv=v24))
    return out


def sigtime(ct):
    return time.strftime("%d %b %H:%M UTC", time.gmtime((ct + 1) / 1000))


def still_valid(s):
    """True if the live price is still inside the entry zone (or up to BACK_R of risk on the better side). Fails closed on a price error."""
    try:
        p = last_price(s['base'])
    except Exception as e:
        print("price check failed", s["base"], repr(e)[:80]); return False, None
    if s.get("lim"):
        return ((p > s["stop"]) if s["dir"] == "long" else (p < s["stop"])), p
    risk = abs(s["entry"] - s["stop"])
    ok = (s["entry"] - BACK_R * risk < p <= s["zhi"]) if s["dir"] == "long" else (s["zlo"] <= p < s["entry"] + BACK_R * risk)
    return ok, p


def block(s):
    if s["dir"] == "pre":
        return f"WATCH | {s['base']}/USDT\nLevel: {fmt(s['level'])} | Price: {fmt(s['entry'])}"
    if s.get("info"):
        return f"{s['base']}/USDT | BEARISH (info only)\nClose: {fmt(s['entry'], s['entry'])}\n40-bar low: {fmt(s['level'], s['entry'])}\nSignal time: {sigtime(s['ct'])}"
    side = "LONG" if s["dir"] == "long" else "SHORT"
    if s.get("lim"):
        return f"{s['base']}/USDT | {side}\nLimit order at {fmt(s['entry'], s['entry'])}. Cancel if not filled within {ENTRY_LIM_H}h.\nStop: {fmt(s['stop'], s['entry'])} | TP1: {fmt(s['tp1'], s['entry'])} | TP2: {fmt(s['tp2'], s['entry'])} | TP3: {fmt(s['tp3'], s['entry'])}\nClose 40% at TP1, 30% at TP2, 30% at TP3. After TP1, stop moves to entry.\nSignal time: {sigtime(s['ct'])}"
    return f"{s['base']}/USDT | {side}\nEntry zone: {fmt(s['zlo'], s['entry'])} - {fmt(s['zhi'], s['entry'])}\nDo not enter beyond {fmt(s['zhi'] if s['dir'] == 'long' else s['zlo'], s['entry'])}.\nStop: {fmt(s['stop'], s['entry'])} | TP1: {fmt(s['tp1'], s['entry'])} | TP2: {fmt(s['tp2'], s['entry'])} | TP3: {fmt(s['tp3'], s['entry'])}\nClose 40% at TP1, 30% at TP2, 30% at TP3. After TP1, stop moves to entry.\nSignal time: {sigtime(s['ct'])}"


def foot(s):
    return ""


def messages(sigs):
    longs = [s for s in sigs if s["dir"] == "long"]; shorts = [s for s in sigs if s["dir"] == "short"]; pres = [s for s in sigs if s["dir"] == "pre"]
    return [(s, block(s)) for s in longs + shorts + pres]


def push(text, photo_path=None):
    """Also DM the text (and the chart image, if any) to bot subscribers via the assistant worker. Never raises, never blocks the channel post."""
    url, sec = os.environ.get("PUSH_URL"), os.environ.get("PUSH_SECRET")
    if not url or not sec or os.environ.get("DRY_RUN") == "1" or TEST_CHAT:
        return
    try:
        body = {"text": text}
        if photo_path:
            try:
                import base64
                with open(photo_path, "rb") as f:
                    body["photo_b64"] = base64.b64encode(f.read()).decode()
            except Exception as e:
                print("push photo read failed:", repr(e)[:80])
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-push-secret": sec, "User-Agent": "fat-signals"})
        with urllib.request.urlopen(req, timeout=40) as r:
            print("push:", r.read().decode()[:120])
    except Exception as e:
        print("push failed:", repr(e)[:120])


def send(text, reply_to=None):
    tok, chat = os.environ["BOT_TOKEN"], (TEST_CHAT or os.environ["CHAT_ID"])
    q = {"chat_id": chat, "text": text, "disable_web_page_preview": "true"}
    if reply_to:
        q["reply_to_message_id"] = reply_to; q["allow_sending_without_reply"] = "true"
    data = urllib.parse.urlencode(q).encode()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=25) as r:
                res = json.load(r)
            push(text)
            return res
        except urllib.error.HTTPError as e:
            print("Telegram error:", e.code, e.read().decode()[:300])
            raise SystemExit(1)
        except (urllib.error.URLError, OSError) as e:
            print("Telegram network error, retry", attempt + 1, repr(e)[:80])
            time.sleep(3 * (attempt + 1))
    raise SystemExit(1)


def send_photo(path, caption):
    tok, chat = os.environ["BOT_TOKEN"], (TEST_CHAT or os.environ["CHAT_ID"])
    b = "----fat" + str(int(time.time() * 1000))
    def part(n, v): return (f"--{b}\r\nContent-Disposition: form-data; name=\"{n}\"\r\n\r\n{v}\r\n").encode()
    body = part("chat_id", chat) + part("caption", caption) + f"--{b}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"signal.png\"\r\nContent-Type: image/png\r\n\r\n".encode() + open(path, "rb").read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendPhoto", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            res = json.load(r)
        push(caption, path)
        return res
    except urllib.error.HTTPError as e:
        print("Telegram photo error:", e.code, e.read().decode()[:300])
        return None
    except (urllib.error.URLError, OSError) as e:
        print("Telegram photo network error:", repr(e)[:80])
        return None



def hhmm(ms):
    return time.strftime("%d %b %H:00-%H:59 UTC", time.gmtime(ms / 1000))


def hit(sg, c, level, kind):
    """kind: 'stop' or 'tp'. Direction aware."""
    long_ = sg["dir"] == "long"
    if kind == "stop":
        return c["l"] <= level if long_ else c["h"] >= level
    return c["h"] >= level if long_ else c["l"] <= level


def track_events(o, hours):
    """Walk closed 1h candles after the last processed one. Returns (events, still_open). Stop is checked first in each candle; the breakeven stop applies from the candle after TP1."""
    ev = []
    for c in hours:
        if c["t"] <= o["last_t"]:
            continue
        o["last_t"] = c["t"]
        if o["status"] == "pending":
            if hit(o, c, o["entry"], "stop"):   # the limit is touched (long: low <= entry, short: high >= entry)
                o["ft"] = c["t"]
                ev.append(("fill", f"{o['base']}/USDT | Limit order filled\nTime: {hhmm(c['t'])}\nEntry: {fmt(o['entry'], o['entry'])}"))
                if hit(o, c, o["stop"], "stop"):   # stop touched in the same candle: counted as stopped
                    ev.append(("stop", f"{o['base']}/USDT | Stopped\nTime: {hhmm(c['t'])}\nStop: {fmt(o['stop'], o['entry'])}"))
                    return ev, False
                o["status"] = "open"
            elif c["ct"] >= o["ct"] + ENTRY_LIM_H * 3600 * 1000:
                ev.append(("cancel", f"{o['base']}/USDT | Limit order cancelled\nNot filled within {ENTRY_LIM_H}h. Do not enter this signal."))
                return ev, False
            continue
        if hit(o, c, o["stop"], "stop"):
            if o["status"] in ("tp1", "tp2"):
                ev.append(("be", f"{o['base']}/USDT | Stopped at entry\nTime: {hhmm(c['t'])}\nEntry: {fmt(o['entry'], o['entry'])}"))
            else:
                ev.append(("stop", f"{o['base']}/USDT | Stopped\nTime: {hhmm(c['t'])}\nStop: {fmt(o['stop'], o['entry'])}"))
            return ev, False
        if o["status"] == "open" and hit(o, c, o["tp1"], "tp"):
            o["status"] = "tp1"; o["stop"] = o["entry"]
            ev.append(("tp1", f"{o['base']}/USDT | TP1 hit\nTime: {hhmm(c['t'])}\nStop moved to entry: {fmt(o['entry'], o['entry'])}"))
        if o["status"] == "tp1" and hit(o, c, o["tp2"], "tp"):
            ev.append(("tp2", f"{o['base']}/USDT | TP2 hit\nTime: {hhmm(c['t'])}"))
            if not o.get("tp3"):
                return ev, False
            o["status"] = "tp2"
        if o["status"] == "tp2" and hit(o, c, o["tp3"], "tp"):
            ev.append(("tp3", f"{o['base']}/USDT | TP3 hit\nTime: {hhmm(c['t'])}"))
            return ev, False
    if o.get("xw") and o["status"] == "open" and not o.get("expired") and hours and hours[-1]["ct"] >= o["ct"] + ENTRY_H * 3600 * 1000:
        o["expired"] = True
        ev.append(("expired", f"{o['base']}/USDT | Expired\nEntry window closed. Do not enter this signal now.\nStill tracked for stop and targets."))
    if hours and hours[-1]["ct"] >= o.get("ft", o["ct"]) + HOLD_H * 3600 * 1000 and o["status"] != "pending":
        ev.append(("exit", f"{o['base']}/USDT | Closed\nTime limit reached ({HOLD_H // 24} days)\nPrice: {fmt(hours[-1]['c'])}"))
        return ev, False
    return ev, True


def track(dry):
    if not os.path.exists(OPEN):
        return
    opens = json.load(open(OPEN))
    for o in list(opens):
        try:
            hours = candles(o["base"] + "USDT", "1h", 500)
        except Exception as e:
            print("track skip", o["base"], e, file=sys.stderr); continue
        ev, alive = track_events(o, hours)
        for kind, text in ev:
            print(f"[{o['base']}] {kind}: {text!r}")
            if dry:
                continue
            cl = classify(o["base"] + "USDT")
            if cl is not True:
                print(f"[{o['base']}] {'verified non-crypto' if cl is False else 'classification unknown'} - follow-up not published (state still updated)")
                continue
            send(text, o.get("msg_id"))
            time.sleep(2)
        if not alive:
            opens.remove(o)
        if not dry:
            json.dump(opens, open(OPEN, "w"))


def sample():
    """TEST_CHAT mode: newest historical break40 limit signal, sent only to TEST_CHAT with its chart and the fill / cancel follow-ups, all marked TEST."""
    sigs = [x for x in scan(backs=range(0, 60)) if x.get("lim")]
    if not sigs:
        print("no sample signal found"); return
    sg = max(sigs, key=lambda x: x["ct"])
    m = "TEST SAMPLE (historical signal, not live)\n" + block(sg)
    ok = False; res = None
    try:
        import chart
        cs = [x for x in candles(sg["base"] + "USDT", "4h", 200) if x["ct"] <= sg["ct"]]
        chart.make_chart(sg, cs[-150:], "/tmp/sig.png"); res = send_photo("/tmp/sig.png", m); ok = bool(res)
    except Exception as ex:
        print("chart failed:", repr(ex)[:200])
    if not ok:
        res = send(m)
    mid = res["result"]["message_id"]
    o = dict(base=sg["base"], dir=sg["dir"], entry=sg["entry"])
    send("TEST SAMPLE (follow-up 1 of 2)\n" + f"{o['base']}/USDT | Limit order filled\nTime: {hhmm(sg['ct'] + 1)}\nEntry: {fmt(o['entry'], o['entry'])}", mid)
    send("TEST SAMPLE (follow-up 2 of 2, only if never filled)\n" + f"{o['base']}/USDT | Limit order cancelled\nNot filled within {ENTRY_LIM_H}h. Do not enter this signal.", mid)


def main():
    dry = os.environ.get("DRY_RUN") == "1"
    if TEST_CHAT:
        sample(); return
    track(dry)
    if os.environ.get("TRACK_ONLY") == "1":
        return
    sent = json.load(open(STATE)) if os.path.exists(STATE) else []
    sigs = scan()
    print(f"signals found: {len(sigs)}; already sent: {len(sent)}")
    new = [s for s in sigs if s["key"] not in sent]
    cls = {s["key"]: classify(s["base"] + "USDT") for s in new}
    nc = [s for s in new if cls[s["key"]] is False]
    for s in nc:
        print(f"SKIP not crypto {s['base']}")
        sent.append(s["key"])
    if nc and os.environ.get("DRY_RUN") != "1":
        json.dump(sent[-500:], open(STATE, "w"))
    for s in new:
        if cls[s["key"]] is None:
            print(f"HOLD {s['base']}: classification unknown - not sent, not marked sent (re-evaluated next scan)")
    new = [s for s in new if cls[s["key"]] is True]
    # Short risk control (Joseph, Dec 7): max MAX_SHORTS new shorts per scan batch (top by 24h volume).
    shorts = sorted([s for s in new if s["dir"] == "short"], key=lambda s: -s.get("qv", 0))
    if shorts:
        dropped = shorts[MAX_SHORTS:]
        for s in dropped:
            print(f"SKIP short cap {s['base']} (max {MAX_SHORTS} per batch)")
            sent.append(s["key"])
        if dropped and os.environ.get("DRY_RUN") != "1":
            json.dump(sent[-500:], open(STATE, "w"))
        gone = {s["key"] for s in dropped}
        new = [s for s in new if s["key"] not in gone]
    for sg, m in messages(new):
        if sg["dir"] != "pre":
            ok, p = still_valid(sg)
            if not ok:
                print(f"SKIP stale {sg['base']} {sg['dir']}: price {p}, zone {sg['zlo']:.8g}-{sg['zhi']:.8g}, entry {sg['entry']:.8g}")
                continue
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
        ok = False; res = None
        if os.environ.get("CHARTS") == "1" and sg["dir"] != "pre":
            try:
                import chart
                p = "/tmp/sig.png"
                chart.make_chart(sg, candles(sg["base"] + "USDT", "4h", 150), p)
                res = send_photo(p, m); ok = bool(res)
            except Exception as ex:
                print("chart failed:", repr(ex)[:200])
        if not ok:
            res = send(m)
        sent.append(sg["key"])
        if sg["dir"] != "pre" and not sg.get("info"):
            try:
                op = json.load(open(OPEN)) if os.path.exists(OPEN) else []
                op.append(dict(key=sg["key"], base=sg["base"], dir=sg["dir"], entry=sg["entry"], stop=sg["stop"], tp1=sg["tp1"], tp2=sg["tp2"], tp3=sg.get("tp3"), xw=not sg.get("lim"), lim=bool(sg.get("lim")), ct=sg["ct"], last_t=sg["ct"], status="pending" if sg.get("lim") else "open", msg_id=res["result"]["message_id"]))
                json.dump(op, open(OPEN, "w"))
            except Exception as ex:
                print("open.json failed:", repr(ex)[:100])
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
