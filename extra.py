"""ForAllTraders EXTRA strategies (separate from the 4h bot). Educational only, not financial advice.
 BYRSA 1H: ADX(14) wake-up (>=20, was <18 three bars ago, rising), DI direction, daily EMA50/200 agrees. Stop 3 ATR(1h), target 1.5R, TP1 halfway, 10-bar cooldown.
 CARTHAGE 15m / 1H: ATLAS trend+RSI engine + triggers TPB / RSIT / BRKRT, 4h EMA50/200 filter, stop 1.5 ATR(4h), target 2R-2.5R, TP1 halfway.
 Entry zone 0.5R, "Do not enter beyond". TP1 capped at 4% from entry.
Env: BOT_TOKEN, EXTRA_CHAT (test chat only), DRY_RUN=1 prints only, TRACK_ONLY=1, MAX_BYRSA, MAX_CARTHAGE (per scan)."""
import os, sys, time, urllib.request, urllib.parse, urllib.error, re, base64
from concurrent.futures import ThreadPoolExecutor
import json,bisect
FEE=0.0025
def ema(v,n):
    k=2/(n+1);o=[];e=v[0]
    for x in v: e=x*k+e*(1-k);o.append(e)
    return o
def rma(v,n,start=0):
    o=[float('nan')]*len(v);a=None
    for i in range(start,len(v)):
        if v[i]!=v[i]: continue
        if a is None:
            if i-start+1==n: a=sum(v[start:i+1])/n;o[i]=a
        else: a=(a*(n-1)+v[i])/n;o[i]=a
    return o
def sma(v,n):
    o=[float('nan')]*len(v);s=0
    for i,x in enumerate(v):
        s+=x
        if i>=n: s-=v[i-n]
        if i>=n-1:o[i]=s/n
    return o
def trs(c):
    t=[c[0][2]-c[0][3]]
    for i in range(1,len(c)): t.append(max(c[i][2]-c[i][3],abs(c[i][2]-c[i-1][4]),abs(c[i][3]-c[i-1][4])))
    return t
def atr(c,n=14): return rma(trs(c),n)
def dmi(c,n=14):
    up=[0];dn=[0]
    for i in range(1,len(c)):
        u=c[i][2]-c[i-1][2];d=c[i-1][3]-c[i][3]
        up.append(u if u>d and u>0 else 0);dn.append(d if d>u and d>0 else 0)
    tr=rma(trs(c),n);pu=rma(up,n);pd=rma(dn,n)
    dip=[];dim=[];dx=[]
    for i in range(len(c)):
        if tr[i]!=tr[i] or tr[i]==0 or pu[i]!=pu[i]: dip.append(float('nan'));dim.append(float('nan'));dx.append(float('nan'));continue
        a=100*pu[i]/tr[i];b=100*pd[i]/tr[i];dip.append(a);dim.append(b);dx.append(100*abs(a-b)/(a+b) if a+b else 0)
    first=next((i for i,x in enumerate(dx) if x==x),len(dx))
    adx=rma(dx,n,first)
    return dip,dim,adx
def rsi(cl,n):
    g=[0];l=[0]
    for i in range(1,len(cl)):
        d=cl[i]-cl[i-1];g.append(max(d,0));l.append(max(-d,0))
    ag=rma(g,n,1);al=rma(l,n,1);o=[]
    for a,b in zip(ag,al):
        if a!=a or b!=b:o.append(float('nan'))
        elif b==0:o.append(100.0)
        else:o.append(100-100/(1+a/b))
    return o
def trend_series(c,fast=50,slow=200):
    cl=[x[4] for x in c];ef=ema(cl,fast);es=ema(cl,slow)
    return [(1 if ef[i]>es[i] else -1 if ef[i]<es[i] else 0) if i>=slow else 0 for i in range(len(c))]
def align(htf,period_ms,ltf,vals):
    """for each ltf bar (close time=t+ltf_ms), latest htf bar with close<=that. vals indexed by htf."""
    ends=[x[0]+period_ms for x in htf]
    return ends
def capped_tp(e,d,dist,rr):
    tp=e+d*rr*dist;cap=e*0.04
    if abs(tp-e)/2>cap:
        if 2*cap/dist<1.5:return None
        return e+d*2*cap
    return tp

def signals_for(c, t4v, a4v, per_ms, h4, minConf=85, win=8):
    n=len(c);O=[x[1] for x in c];H=[x[2] for x in c];L=[x[3] for x in c];C=[x[4] for x in c];V=[x[5] for x in c]
    eF=ema(C,50);eS=ema(C,200);e20=ema(C,20);rs=rsi(C,14);r3=rsi(C,3);at=atr(c);atAvg=sma([x if x==x else 0 for x in at],50);vAvg=sma(V,20)
    dip,dim,adx=dmi(c)
    nan=float('nan')
    lastHigh=lastLow=None;prevHigh=prevLow=None
    upLevel=dnLevel=None;upBar=dnBar=None
    lastRaw=-10**6;buyBar=sellBar=None;buyConf=sellConf=0
    cats=[0]*n  # recent bull/bear component flags
    bullc=[False]*n;bearc=[False]*n
    tpbLB=tpbLS=rsLB=rsLS=brLB=brLS=-10**6
    bk=[]  # (level,bar,dir)
    ends=[x[0]+per_ms for x in h4]
    out=[]
    for i in range(1,n):
        prevHigh,prevLow=lastHigh,lastLow
        if i>=10:
            isH=isL=True
            for j in range(1,6):
                if not(H[i-5]>H[i-5-j]) or not(H[i-5]>=H[i-5+j]): isH=False
                if not(L[i-5]<L[i-5-j]) or not(L[i-5]<=L[i-5+j]): isL=False
            if isH:lastHigh=H[i-5]
            if isL:lastLow=L[i-5]
        if i<210 or at[i]!=at[i] or eS[i]!=eS[i] or vAvg[i]!=vAvg[i] or atAvg[i]!=atAvg[i]: 
            # still need state updates minimal; skip until warm
            continue
        a=at[i]
        bullTrend=eF[i]>eS[i] and C[i]>eF[i];bearTrend=eF[i]<eS[i] and C[i]<eF[i]
        strength=abs(eF[i]-eS[i])/a if a>0 else 0
        rsiBull=50<rs[i]<70;rsiBear=30<rs[i]<50
        atlasB=bullTrend and rsiBull and strength>0.5;atlasS=bearTrend and rsiBear and strength>0.5
        volOk=vAvg[i]==0 or V[i]>vAvg[i]
        bullOB=C[i-2]<O[i-2] and C[i-1]>O[i-1] and C[i]>O[i] and C[i-1]<C[i] and volOk
        bearOB=C[i-2]>O[i-2] and C[i-1]<O[i-1] and C[i]<O[i] and C[i-1]>C[i] and volOk
        bullFVG=L[i]>H[i-2] and C[i-1]>H[i-2];bearFVG=H[i]<L[i-2] and C[i-1]<L[i-2]
        H20=max(H[i-20:i]);L20=min(L[i-20:i])
        liqH=H[i]>H20 and C[i]<H20;liqL=L[i]<L20 and C[i]>L20
        bosU=prevHigh is not None and lastHigh is not None and C[i]>lastHigh and C[i-1]<=prevHigh
        bosD=prevLow is not None and lastLow is not None and C[i]<lastLow and C[i-1]>=prevLow
        bullc[i]=bullOB or bullFVG or liqL;bearc[i]=bearOB or bearFVG or liqH
        rH=max(H[i-50:i]);rL=min(L[i-50:i]);rH1=max(H[i-51:i-1]);rL1=min(L[i-51:i-1])
        low3=min(C[i-2:i+1]);high3=max(C[i-2:i+1])
        if C[i]>rH and C[i-1]<=rH1:upLevel=rH;upBar=i
        if C[i]<rL and C[i-1]>=rL1:dnLevel=rL;dnBar=i
        sahB=upBar is not None and i-upBar==2 and low3>upLevel
        sahS=dnBar is not None and i-dnBar==2 and high3<dnLevel
        tU=eF[i]>eS[i] and C[i]>eS[i];tD=eF[i]<eS[i] and C[i]<eS[i]
        hanB=tU and rs[i-1]<40 and rs[i]>rs[i-1] and C[i]>O[i]
        hanS=tD and rs[i-1]>60 and rs[i]<rs[i-1] and C[i]<O[i]
        recentBull=any(bullc[max(0,i-5):i+1]);recentBear=any(bearc[max(0,i-5):i+1])
        carB=recentBull and bosU;carS=recentBear and bosD
        eliteB=sum(map(bool,(atlasB,carB,sahB,hanB)));eliteS=sum(map(bool,(atlasS,carS,sahS,hanS)))
        quiet=i-1-lastRaw>=10
        fired=(atlasB or atlasS) and quiet
        if atlasB or atlasS:lastRaw=i
        atrOk=1 if a>atAvg[i]*0.8 else 0
        cB=sum(map(bool,(bullTrend,rsiBull,eliteB>=2,atrOk,strength>1)));cS=sum(map(bool,(bearTrend,rsiBear,eliteS>=2,atrOk,strength>1)))
        confB=55+9*cB;confS=55+9*cS
        if fired and atlasB and confB>=minConf:buyBar=i;buyConf=confB
        if fired and atlasS and confS>=minConf:sellBar=i;sellConf=confS
        markB=buyBar is not None and i-buyBar<=win;markS=sellBar is not None and i-sellBar<=win
        # triggers
        up=eF[i]>eS[i] and C[i]>eS[i]   # NOTE: pine uses e200 = ema(close,200) same as eS
        dn=eF[i]<eS[i] and C[i]<eS[i]
        ad=adx[i]
        tpbB=tpbS=False
        if ad==ad and ad>18:
            if up and C[i-1]<e20[i-1] and C[i]>e20[i] and C[i]>O[i] and L[i-1]>eF[i-1]-0.5*a:
                if i-tpbLB>=6:tpbB=True;tpbLB=i
            elif dn and C[i-1]>e20[i-1] and C[i]<e20[i] and C[i]<O[i] and H[i-1]<eF[i-1]+0.5*a:
                if i-tpbLS>=6:tpbS=True;tpbLS=i
        rsB=rsS=False
        if r3[i]==r3[i]:
            if up and r3[i]<15:
                if i-rsLB>=6:rsB=True;rsLB=i
            elif dn and r3[i]>85:
                if i-rsLS>=6:rsS=True;rsLS=i
        hh30=max(H[i-30:i]);ll30=min(L[i-30:i])
        brB=brS=False
        for k in range(len(bk)-1,-1,-1):
            lv,bb,dd=bk[k];age=i-bb
            if age>6:del bk[k]
            elif age>=2:
                hit=(L[i]<=lv+0.3*a and C[i]>lv and C[i]>O[i]) if dd>0 else (H[i]>=lv-0.3*a and C[i]<lv and C[i]<O[i])
                if hit:
                    if dd>0 and i-brLB>=6:brB=True;brLB=i
                    if dd<0 and i-brLS>=6:brS=True;brLS=i
                    del bk[k]
        if up and C[i]>hh30 and C[i-1]<=hh30:bk.append((hh30,i,1))
        elif dn and C[i]<ll30 and C[i-1]>=ll30:bk.append((ll30,i,-1))
        # 4h trend/atr
        tc=c[i][0]+(c[1][0]-c[0][0]);j=bisect.bisect_right(ends,tc)-1
        if j<1:continue
        t4=t4v[j];atrH=a4v[j]
        if t4==0 or atrH!=atrH:continue
        rrB=2.0 if tpbB else 2.5 if rsB else 2.5 if (brB and ad>=20) else None
        rrS=2.0 if tpbS else 2.5 if rsS else 2.5 if (brS and ad>=20) else None
        trigB="TPB" if tpbB else "RSIT" if rsB else "BRKRT";trigS="TPB" if tpbS else "RSIT" if rsS else "BRKRT"
        for dr,ok,rr,trig in ((1,markB and t4==1 and rrB is not None,rrB,trigB),(-1,markS and t4==-1 and rrS is not None,rrS,trigS)):
            if not ok:continue
            e=C[i];dist=1.5*atrH;tp=capped_tp(e,dr,dist,rr)
            if tp is None:continue
            out.append((i,dr,e,dist,e+(tp-e)/2,tp,trig))
    return out

API = os.environ.get("BINANCE_API", "https://data-api.binance.vision/api/v3")
BAD = re.compile(r"(UP|DOWN|BULL|BEAR)USDT$")
STABLE = re.compile(r"^(USDC|FDUSD|TUSD|USDP|DAI|EUR|EURI|AEUR|USD1|BUSD|UST|USDE|XUSD|PAXG|U|RLUSD|USDT)USDT$")
TOKENIZED = re.compile(r"^(WBTC|WBETH|BFUSD|SUSDE|GRAM|SOXLB|SOXSB|SNXXB|SNDKB|INTCB|ANTB|XAUT|NVDAB|TSLAB|AAPLB|MSTRB|COINB|CRCLB|HOODB|AMZNB|GOOGLB|METAB|MSFTB|MUB|MARSCOIN|SPCXB|RWUSD)USDT$")
STOCKB = re.compile(r"^[A-Z0-9]{3,}BUSDT$")
ASCII_ONLY = re.compile(r"^[A-Z0-9]+USDT$")
STATE = "sent_extra.json"; OPEN = "open_extra.json"
MAX_BYRSA = int(os.environ.get("MAX_BYRSA", "3")); MAX_CARTHAGE = int(os.environ.get("MAX_CARTHAGE", "2"))
ZONE_R = 0.25; BACK_R = 0.5
PER = {"15m": 900000, "1h": 3600000}
LATE_MS = {"15m": 45 * 60000, "1h": 75 * 60000}   # newest closed bar must have closed this recently
HOLD_H = {"BYRSA": 96, "CARTHAGE15": 48, "CARTHAGE1": 96}
TEST_CHAT = os.environ.get("TEST_CHAT")   # set = send only there, no push, no state saved, newest historical signal per strategy
SAMPLE = bool(TEST_CHAT)


def get(path):
    err = None
    for i in range(4):
        try:
            with urllib.request.urlopen(API + path, timeout=25) as r:
                return json.load(r)
        except Exception as e:
            err = e; time.sleep(2)
    raise err


def candles(sym, itv, limit):
    rows = get(f"/klines?symbol={sym}&interval={itv}&limit={limit}")
    now = time.time() * 1000
    return [[r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])] for r in rows if r[6] < now]


def fmt(p, ref):
    if ref >= 100: return f"{p:,.2f}"
    if ref >= 1: return f"{p:.4f}"
    if ref >= 0.01: return f"{p:.5f}"
    return f"{p:.8f}"


def byrsa_signal(h, dd, any_bar=False):
    """Signal on the last closed 1h bar, or None."""
    n = len(h)
    if n < 300 or len(dd) < 210: return None
    dip, dim, adx = dmi(h); a = atr(h); tdv = trend_series(dd); dend = [x[0] + 86400000 for x in dd]
    last = {1: -10**6, -1: -10**6}; res = None
    for i in range(60, n):
        if adx[i] != adx[i] or adx[i-3] != adx[i-3] or a[i] != a[i]: continue
        if not (adx[i] >= 20 and adx[i-3] < 18 and adx[i] > adx[i-1]): continue
        dr = 1 if dip[i] > dim[i] else -1 if dim[i] > dip[i] else 0
        if not dr: continue
        j = bisect.bisect_right(dend, h[i][0] + 3600000) - 1
        if j < 0 or tdv[j] != dr: continue
        if i - last[dr] < 10: continue
        last[dr] = i
        if i == n - 1 or any_bar:
            e = h[i][4]; dist = 3 * a[i]; tp = capped_tp(e, dr, dist, 1.5)
            if tp is None: return None
            res = (i, dr, e, dist, e + (tp - e) / 2, tp, "")
    return res



def carth_sigs(c, t4, a4, h4):
    n = len(c); r = signals_for(c, t4, a4, 14400000, h4)
    if SAMPLE: return r[-1:]
    return [x for x in r if x[0] == n - 1]


def one(t):
    s = t["symbol"]; base = s[:-4]; out = []
    try:
        now = time.time() * 1000
        h4 = candles(s, "4h", 300)
        if len(h4) < 260: return out
        t4 = trend_series(h4); a4 = atr(h4); jobs = []
        h = candles(s, "1h", 500)
        if SAMPLE or (h and now - (h[-1][0] + 3600000) <= LATE_MS["1h"]):
            dd = candles(s, "1d", 300)
            b = byrsa_signal(h, dd, SAMPLE)
            if b: jobs.append(("BYRSA", "1h", h, b))
            for sg in carth_sigs(h, t4, a4, h4): jobs.append(("CARTHAGE1", "1h", h, sg))
        m15 = candles(s, "15m", 1000)
        if SAMPLE or (m15 and now - (m15[-1][0] + 900000) <= LATE_MS["15m"]):
            for sg in carth_sigs(m15, t4, a4, h4): jobs.append(("CARTHAGE15", "15m", m15, sg))
        for tag, itv, c, (i, dr, e, dist, tp1, tp, trig) in jobs:
            zone = ZONE_R * dist
            zlo, zhi = (e, e + zone) if dr == 1 else (e - zone, e)
            out.append(dict(key=f"{s}|{tag}|{c[i][0]}", base=base, tag=tag, itv=itv, dir="long" if dr == 1 else "short", entry=e, stop=e - dr * dist, tp1=tp1, tp2=tp, zlo=zlo, zhi=zhi, ct=c[i][0] + PER[itv] - 1, qv=0.0, cs=c[:i + 1]))
    except Exception as e:
        print("skip", s, repr(e)[:80], file=sys.stderr)
    return out


def collect():
    tick = get("/ticker/24hr")
    syms = [t for t in tick if t["symbol"].endswith("USDT") and not BAD.search(t["symbol"]) and not STABLE.search(t["symbol"]) and not TOKENIZED.search(t["symbol"]) and not STOCKB.search(t["symbol"]) and ASCII_ONLY.search(t["symbol"])]
    syms.sort(key=lambda t: -float(t["quoteVolume"]))
    top = syms[:100]; qv = {t["symbol"][:-4]: float(t["quoteVolume"]) for t in top}
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(one, top))
    out = [s for r in res for s in r]
    for s in out: s["qv"] = qv.get(s["base"], 0)
    if SAMPLE:   # newest signal per strategy only
        best = {}
        for s in out:
            if s["tag"] not in best or s["ct"] > best[s["tag"]]["ct"]: best[s["tag"]] = s
        out = list(best.values())
    return out


def sigtime(ct):
    return time.strftime("%d %b %H:%M UTC", time.gmtime((ct + 1) / 1000))


def block(s):
    side = "LONG" if s["dir"] == "long" else "SHORT"; e = s["entry"]
    y = s["zhi"] if s["dir"] == "long" else s["zlo"]
    lbl = {"BYRSA": "BRS", "CARTHAGE15": "CRT15", "CARTHAGE1": "CRT1H"}[s["tag"]]
    return (f"{lbl} | {s['base']}/USDT | {side}\nEntry zone: {fmt(s['zlo'], e)} - {fmt(s['zhi'], e)}\nDo not enter beyond {fmt(y, e)}.\n"
            f"Stop: {fmt(s['stop'], e)} | TP1: {fmt(s['tp1'], e)} | TP2: {fmt(s['tp2'], e)}\nClose half at TP1, stop moves to entry, rest at TP2.\nSignal time: {sigtime(s['ct'])}")


def still_valid(s):
    try:
        p = float(get(f"/ticker/price?symbol={s['base']}USDT")["price"])
    except Exception:
        print("price check failed", s["base"]); return False, None
    risk = abs(s["entry"] - s["stop"])
    ok = (s["entry"] - BACK_R * risk < p <= s["zhi"]) if s["dir"] == "long" else (s["zlo"] <= p < s["entry"] + BACK_R * risk)
    return ok, p


def push(text, photo_path=None):
    url, sec = os.environ.get("PUSH_URL"), os.environ.get("PUSH_SECRET")
    if not url or not sec or os.environ.get("DRY_RUN") == "1" or TEST_CHAT: return
    try:
        body = {"text": text}
        if photo_path:
            with open(photo_path, "rb") as f: body["photo_b64"] = base64.b64encode(f.read()).decode()
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-push-secret": sec, "User-Agent": "fat-signals"})
        with urllib.request.urlopen(req, timeout=40) as r: print("push:", r.read().decode()[:120])
    except Exception as e:
        print("push failed:", repr(e)[:120])


def chat_id():
    return TEST_CHAT or os.environ["CHAT_ID"]


def send(text, reply_to=None):
    tok = os.environ["BOT_TOKEN"]
    q = {"chat_id": chat_id(), "text": text, "disable_web_page_preview": "true"}
    if reply_to: q["reply_to_message_id"] = reply_to; q["allow_sending_without_reply"] = "true"
    data = urllib.parse.urlencode(q).encode()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=25) as r:
                res = json.load(r)
            push(text); return res
        except urllib.error.HTTPError as e:
            print("Telegram error:", e.code, e.read().decode()[:300]); raise SystemExit(1)
        except (urllib.error.URLError, OSError):
            time.sleep(3 * (attempt + 1))
    raise SystemExit(1)


def send_photo(path, caption):
    tok = os.environ["BOT_TOKEN"]; b = "----fat" + str(int(time.time() * 1000))
    def part(n, v): return (f"--{b}\r\nContent-Disposition: form-data; name=\"{n}\"\r\n\r\n{v}\r\n").encode()
    body = part("chat_id", chat_id()) + part("caption", caption) + f"--{b}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"signal.png\"\r\nContent-Type: image/png\r\n\r\n".encode() + open(path, "rb").read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendPhoto", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r: res = json.load(r)
        push(caption, path); return res
    except Exception as e:
        print("Telegram photo failed:", repr(e)[:120]); return None


def make_photo(s, path):
    import chart_x
    cs = [dict(t=x[0], o=x[1], h=x[2], l=x[3], c=x[4], v=x[5]) for x in s["cs"][-150:]]
    chart_x.make_chart(s, cs, path)


def hhmm(ms):
    return time.strftime("%d %b %H:%M UTC", time.gmtime(ms / 1000))


def track(dry):
    if not os.path.exists(OPEN) or SAMPLE: return
    opens = json.load(open(OPEN))
    for o in list(opens):
        try:
            cs = candles(o["base"] + "USDT", "15m", 1000)
        except Exception:
            continue
        ev = []; alive = True; d = 1 if o["dir"] == "long" else -1
        for c in cs:
            if c[0] <= o["last_t"]: continue
            o["last_t"] = c[0]
            stp = c[3] <= o["stop"] if d == 1 else c[2] >= o["stop"]
            if stp:
                ev.append(("Stopped at entry" if o["status"] == "tp1" else "Stopped", c[0])); alive = False; break
            if o["status"] == "open" and (c[2] >= o["tp1"] if d == 1 else c[3] <= o["tp1"]):
                o["status"] = "tp1"; o["stop"] = o["entry"]; ev.append(("TP1 hit\nStop moved to entry: " + fmt(o["entry"], o["entry"]), c[0]))
            if o["status"] == "tp1" and (c[2] >= o["tp2"] if d == 1 else c[3] <= o["tp2"]):
                ev.append(("TP2 hit", c[0])); alive = False; break
        if alive and cs and cs[-1][0] + 900000 >= o["ct"] + HOLD_H[o["tag"]] * 3600000:
            ev.append((f"Closed\nTime limit reached\nPrice: {fmt(cs[-1][4], o['entry'])}", cs[-1][0])); alive = False
        for e, t in ev:
            text = f"{o['base']}/USDT | {e.split(chr(10))[0]}\nTime: {hhmm(t)}" + ("".join("\n" + x for x in e.split("\n")[1:]))
            print(text)
            if not dry: send(text, o.get("msg_id")); time.sleep(2)
        if not alive: opens.remove(o)
        if not dry: json.dump(opens, open(OPEN, "w"))


def main():
    dry = os.environ.get("DRY_RUN") == "1"
    track(dry)
    if os.environ.get("TRACK_ONLY") == "1": return
    sent = json.load(open(STATE)) if os.path.exists(STATE) else []
    new = [s for s in collect() if s["key"] not in sent or SAMPLE]
    keep = []
    if SAMPLE:
        keep = new
    else:
        caps = {"BYRSA": MAX_BYRSA, "CARTHAGE15": MAX_CARTHAGE, "CARTHAGE1": MAX_CARTHAGE}
        for tag, cap in caps.items():
            grp = sorted([s for s in new if s["tag"] == tag], key=lambda s: -s["qv"])
            for s in grp[cap:]:
                print("SKIP cap", tag, s["base"]); sent.append(s["key"])
            keep += grp[:cap]
    print(f"new signals: {len(keep)}")
    for s in keep:
        if not SAMPLE:
            ok, p = still_valid(s)
            if not ok:
                print(f"SKIP stale {s['tag']} {s['base']}: price {p}"); sent.append(s["key"]); continue
        m = block(s)
        if SAMPLE: m = "TEST SAMPLE (" + {"BYRSA": "section A", "CARTHAGE15": "section B", "CARTHAGE1": "section C"}[s["tag"]] + ", historical, not a live signal)\n" + m
        if dry:
            print("--- DRY RUN ---\n" + m); continue
        res = None
        try:
            make_photo(s, "/tmp/sig_x.png"); res = send_photo("/tmp/sig_x.png", m)
        except Exception as ex:
            print("chart failed:", repr(ex)[:200])
        if not res: res = send(m)
        if SAMPLE: time.sleep(2); continue
        sent.append(s["key"])
        try:
            op = json.load(open(OPEN)) if os.path.exists(OPEN) else []
            op.append(dict(key=s["key"], base=s["base"], tag=s["tag"], dir=s["dir"], entry=s["entry"], stop=s["stop"], tp1=s["tp1"], tp2=s["tp2"], ct=s["ct"], last_t=s["ct"], status="open", msg_id=res["result"]["message_id"]))
            json.dump(op, open(OPEN, "w"))
        except Exception as ex:
            print("open_extra failed:", repr(ex)[:100])
        json.dump(sent[-800:], open(STATE, "w")); time.sleep(4)
    if not dry and not SAMPLE: json.dump(sent[-800:], open(STATE, "w"))


if __name__ == "__main__":
    main()
