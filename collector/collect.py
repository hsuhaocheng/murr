"""Murr collector: fetch free public signals and write one feed (schema murr/signal@0).

Usage: python3 collector/collect.py OUT_DIR
Standard library only. Each source is independent: a failing source is
recorded in feed["errors"] and the rest still publish.
"""
import csv, datetime as dt, io, json, os, re, sys, time, urllib.request, zipfile
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

OUT = sys.argv[1] if len(sys.argv) > 1 else "out"
UA = "murr-feed/0.1 (+https://github.com/hsuhaocheng/murr)"
NOW = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
TPE = dt.timezone(dt.timedelta(hours=8))

SOURCES = {
    "usgs": {"name": "U.S. Geological Survey", "home": "https://earthquake.usgs.gov/",
             "license": "US public domain", "credit": "Credit: U.S. Geological Survey", "commercial": "yes"},
    "jma": {"name": "気象庁", "home": "https://www.jma.go.jp/bosai/map.html#contents=earthquake_map",
            "license": "公共データ利用規約 1.0",
            "credit": "出典：気象庁ホームページ（https://www.jma.go.jp/bosai/map.html#contents=earthquake_map）を加工して作成",
            "commercial": "yes"},
    "gdacs": {"name": "GDACS (European Commission JRC / UN OCHA)", "home": "https://www.gdacs.org/",
              "license": "public domain (RSS) / EC CC BY 4.0", "credit": "Source: GDACS (European Commission JRC / UN OCHA)",
              "commercial": "yes, confirm before charging"},
    "eonet": {"name": "NASA EONET", "home": "https://eonet.gsfc.nasa.gov/",
              "license": "NASA open data, no endorsement", "credit": "Source: NASA EONET", "commercial": "yes"},
    "gvp": {"name": "Global Volcanism Program, Smithsonian Institution", "home": "https://volcano.si.edu/",
            "license": "CC0 (terms page)", "credit": "Global Volcanism Program, Smithsonian Institution",
            "commercial": "confirm before charging"},
    "ll2": {"name": "The Space Devs Launch Library 2", "home": "https://thespacedevs.com/llapi",
            "license": "free use with added value", "credit": "Data: The Space Devs Launch Library 2",
            "commercial": "not stated"},
    "swpc": {"name": "NOAA Space Weather Prediction Center", "home": "https://www.swpc.noaa.gov/",
             "license": "US public domain", "credit": "Source: NOAA SWPC", "commercial": "yes"},
    "taipower": {"name": "台灣電力公司", "home": "https://data.gov.tw/dataset/162595",
                 "license": "政府資料開放授權條款 1.0",
                 "credit": "台灣電力公司 今日電力資訊。此開放資料依政府資料開放授權條款 (Open Government Data License) 進行公眾釋出，使用者於遵守本條款各項規定之前提下，得利用之。政府資料開放授權條款：https://data.gov.tw/license",
                 "commercial": "yes"},
    "gdelt": {"name": "The GDELT Project", "home": "https://www.gdeltproject.org/",
              "license": "free for any use, cite and link", "credit": "Data: The GDELT Project, https://www.gdeltproject.org/",
              "commercial": "yes"},
    "wiki": {"name": "Wikimedia pageviews", "home": "https://wikimedia.org/api/rest_v1/",
             "license": "CC0 1.0", "credit": "Pageview data: Wikimedia Foundation (CC0)", "commercial": "yes"},
}

signals, errors, used = [], {}, set()

def get(url, raw=False, timeout=40, tries=1):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Api-User-Agent": UA, "Accept-Encoding": "identity"})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
            break
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(5)
    return b if raw else json.loads(b.decode("utf-8"))

def iso(d):
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def clamp(x):
    return round(max(0.05, min(1.0, x)), 2)

def add(src, sid, t, lat, lon, place, country, topic, kind, title, weight, say, industries=(), data=None, link=None):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return
    used.add(src)
    signals.append({
        "id": f"{src}:{sid}", "t": iso(t), "seen": iso(NOW),
        "lat": round(lat, 3), "lon": round(lon, 3), "place": place, "country": country,
        "topic": topic, "kind": kind, "title": title, "weight": clamp(weight),
        "say_zh": say, "industries": list(industries), "data": data or {},
        "source": src, "link": link or SOURCES[src]["home"],
    })

def tw_time(t):
    return t.astimezone(TPE).strftime("%m/%d %H:%M")

def run(name, fn):
    try:
        fn()
    except Exception as e:  # keep going; record the failure
        errors[name] = f"{type(e).__name__}: {str(e)[:200]}"

# ---------- sources ----------

def usgs():
    seen = set()
    for feed in ("4.5_day", "significant_week"):
        d = get(f"https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/{feed}.geojson")
        for f in d["features"]:
            if f["id"] in seen:
                continue
            seen.add(f["id"])
            p, (lon, lat, depth) = f["properties"], f["geometry"]["coordinates"][:3]
            m = p.get("mag") or 0
            place = p.get("place") or "未知地點"
            area = place.split(" of ")[-1]
            add("usgs", f["id"], dt.datetime.fromtimestamp(p["time"] / 1000, dt.timezone.utc), lat, lon, place, None,
                "earth", "earthquake", f"M{m:g} 地震：{place}", (m - 4) / 3.5,
                f"聽說 {area} 那邊有 {m:g} 級地震，不知道當地的人還好嗎", ["保險"],
                {"mag": m, "depth_km": depth, "tsunami": p.get("tsunami")}, p.get("url"))

def jma():
    d = get("https://www.jma.go.jp/bosai/quake/data/list.json")
    seen = set()
    for e in d:
        if len(seen) >= 25:
            break
        if not e.get("anm") or not e.get("mag") or e.get("eid") in seen:
            continue
        m2 = re.match(r"([+-][\d.]+)([+-][\d.]+)", e.get("cod") or "")
        if not m2:
            continue
        seen.add(e.get("eid"))
        try:
            m = float(e["mag"])
        except ValueError:
            continue
        maxi = e.get("maxi") or "?"
        add("jma", e.get("eid"), dt.datetime.fromisoformat(e["at"]), m2.group(1), m2.group(2), e["anm"], "JP",
            "earth", "earthquake", f"日本 M{m:g}，最大震度 {maxi}：{e['anm']}", (m - 1.5) / 5,
            f"{e['anm']}剛剛搖了一下，震度 {maxi}，住那邊的人應該有感覺", [], {"mag": m, "max_intensity": maxi})

def _child(item, suffix):
    for el in item.iter():
        if el.tag.endswith(suffix) and el.text:
            return el.text.strip()
    return None

def gdacs():
    root = ET.fromstring(get("https://www.gdacs.org/xml/rss.xml", raw=True))
    green_fires = 0
    kinds = {"TC": ("weather", "tropical_cyclone", "熱帶氣旋", ["航運", "保險"]),
             "WF": ("fire", "wildfire", "野火", ["農產品", "保險"]),
             "EQ": ("earth", "earthquake", "地震", ["保險"]), "FL": ("weather", "flood", "洪水", ["農產品", "保險"]),
             "VO": ("earth", "volcano", "火山", ["航空"]), "DR": ("weather", "drought", "乾旱", ["農產品"])}
    for it in root.iter("item"):
        typ = _child(it, "}eventtype") or ""
        if typ not in kinds:
            continue
        lat, lon = _child(it, "}lat"), _child(it, "}long")
        pt = _child(it, "}point")
        if (lat is None or lon is None) and pt:
            lat, lon = pt.split()[:2]
        title = _child(it, "title") or ""
        alert = _child(it, "}alertlevel") or "Green"
        country = _child(it, "}country")
        if typ == "WF" and alert == "Green":
            green_fires += 1
            if green_fires > 15:  # RSS lists many small fires; keep the newest few
                continue
        topic, kind, zh, ind = kinds[typ]
        where = country or (title.split(" in ")[-1].rstrip(".") if " in " in title else title[:60])
        t = parsedate_to_datetime(_child(it, "pubDate")) if _child(it, "pubDate") else NOW
        w = {"Green": 0.3, "Orange": 0.6, "Red": 0.9}.get(alert, 0.3)
        add("gdacs", (_child(it, "}eventid") or title[:30]) + typ, t, lat, lon, where, None, topic, kind,
            f"{zh}（{alert} 級）：{where}", w, f"{where}那邊好像有{zh}", ind, {"alert": alert}, _child(it, "link"))

def eonet():
    d = get("https://eonet.gsfc.nasa.gov/api/v3/events?status=open&days=10&limit=80")
    cat = {"wildfires": ("fire", "wildfire", "野火"), "severeStorms": ("weather", "storm", "風暴"),
           "volcanoes": ("earth", "volcano", "火山"), "seaLakeIce": ("nature", "ice", "冰山"),
           "floods": ("weather", "flood", "洪水"), "dustHaze": ("weather", "dust", "沙塵")}
    for e in d.get("events", []):
        c = e["categories"][0]["id"] if e.get("categories") else ""
        if c not in cat or not e.get("geometry"):
            continue
        g = e["geometry"][-1]
        co = g["coordinates"]
        while isinstance(co[0], list):
            co = co[0]
        topic, kind, zh = cat[c]
        add("eonet", e["id"], dt.datetime.fromisoformat(g["date"].replace("Z", "+00:00")), co[1], co[0], e["title"], None,
            topic, kind, f"{zh}：{e['title']}", 0.3, f"衛星看到 {e['title']} 這邊有{zh}", [], {}, e.get("link"))

def gvp():
    root = ET.fromstring(get("https://volcano.si.edu/news/WeeklyVolcanoRSS.xml", raw=True))
    for it in root.iter("item"):
        title = _child(it, "title") or ""
        pt = _child(it, "}point")
        if not pt:
            continue
        lat, lon = pt.split()[:2]
        name = title.split(" - ")[0]
        new = "New Eruptive" in title
        t = parsedate_to_datetime(_child(it, "pubDate")) if _child(it, "pubDate") else NOW
        add("gvp", name + t.strftime("%Y%m%d"), t, lat, lon, name, None, "earth", "volcano",
            f"火山{'新噴發' if new else '持續活動'}：{name}", 0.8 if new else 0.35,
            f"{name.split(' (')[0]} 火山這週{'開始噴發了' if new else '還在活動'}", ["航空"],
            {"status": "new" if new else "continuing"}, _child(it, "link"))

def ll2():
    d = get("https://ll.thespacedevs.com/2.3.0/launches/upcoming/?limit=15")
    for l in d.get("results", []):
        pad = l.get("pad") or {}
        loc = (pad.get("location") or {}).get("name") or ""
        t = dt.datetime.fromisoformat(l["net"].replace("Z", "+00:00"))
        add("ll2", l["id"], t, pad.get("latitude"), pad.get("longitude"), loc, None, "space", "launch",
            f"火箭預定發射：{l['name']}", 0.5, f"{loc.split(',')[0]} 那邊 {tw_time(t)}（台灣時間）要發射火箭",
            ["衛星通訊", "航太"], {"pad": pad.get("name"), "status": (l.get("status") or {}).get("abbrev")})

def swpc():
    d = get("https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json")
    rows = [r for r in d if isinstance(r, dict)] or [dict(zip(d[0], r)) for r in d[1:]]
    last = rows[-1]
    kp = float(last.get("Kp") or last.get("kp_index") or 0)
    mx = max(float(r.get("Kp") or r.get("kp_index") or 0) for r in rows[-8:])
    t = dt.datetime.fromisoformat(str(last["time_tag"]).replace("Z", "")).replace(tzinfo=dt.timezone.utc)
    mood = "很平靜，今晚大概看不到極光" if mx < 4 else ("有點活躍，高緯度可能有極光" if mx < 6 else "有地磁風暴，極光可能往南擴")
    add("swpc", "kp" + t.strftime("%Y%m%d%H"), t, 80.7, -72.7, "全球地磁", None, "space", "geomagnetic",
        f"地磁{mood.split('，')[0]}（Kp {kp:g}，24 小時最高 {mx:g}）", mx / 9, f"今天太陽活動{mood}",
        ["衛星通訊", "電網"], {"kp": kp, "kp_max_24h": mx})

def taipower():
    d = get("https://service.taipower.com.tw/data/opendata/apply/file/d006020/001.json", timeout=60, tries=3)
    rec = next(r for r in d["records"] if "curr_load" in r)
    load, util = float(rec["curr_load"]), float(rec.get("curr_util_rate") or 0)
    add("taipower", "load" + NOW.strftime("%Y%m%d%H"), NOW, 23.7, 120.96, "台灣電網", "TW", "energy", "grid_load",
        f"台灣用電 {load:g} 萬瓩，使用率 {util:g}%", util / 100, f"台灣現在用電 {load:g} 萬瓩，大概用掉供電能力的 {util:g}%",
        ["電力", "電機"], {"load_10mw": load, "util_pct": util})

CAMEO = {"01": "發表聲明", "02": "呼籲", "03": "表示合作意願", "04": "會談", "05": "外交合作", "06": "物資合作",
         "07": "提供援助", "08": "讓步", "09": "調查", "10": "提出要求", "11": "表示不滿", "12": "拒絕",
         "13": "威脅", "14": "抗議", "15": "展示武力", "16": "降低關係", "17": "施壓", "18": "攻擊",
         "19": "衝突", "20": "大規模暴力"}

def gdelt():
    last = get("http://data.gdeltproject.org/gdeltv2/lastupdate.txt", raw=True).decode()
    url = next(l.split()[-1] for l in last.splitlines() if l.endswith(".export.CSV.zip"))
    try:
        blob = get(url, raw=True, timeout=90)
    except urllib.error.HTTPError:
        # lastupdate.txt sometimes names a file that isn't uploaded yet; use the one 15 minutes earlier
        stamp = dt.datetime.strptime(url.rsplit("/", 1)[1][:14], "%Y%m%d%H%M%S") - dt.timedelta(minutes=15)
        blob = get(url.rsplit("/", 1)[0] + "/" + stamp.strftime("%Y%m%d%H%M%S") + ".export.CSV.zip", raw=True, timeout=90, tries=2)
    z = zipfile.ZipFile(io.BytesIO(blob))
    rows = list(csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace"), delimiter="\t"))
    best = {}
    for r in rows:
        if len(r) < 61 or not r[56] or not r[57]:
            continue
        key = (r[52], r[28])
        n = int(r[33] or 0)
        if key not in best or n > int(best[key][33] or 0):
            best[key] = r
    top = sorted(best.values(), key=lambda r: int(r[33] or 0), reverse=True)[:40]
    for r in top:
        root = r[28].zfill(2)[:2]
        what = CAMEO.get(root, "事件")
        place = r[52]
        violent = root in ("18", "19", "20")
        t = dt.datetime.strptime(r[59], "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc)
        n = int(r[33] or 0)
        add("gdelt", r[0], t, r[56], r[57], place, r[53] or None, "gov" if root in ("03", "04", "05", "06") else "people",
            "news_event", f"{what}：{place.split(',')[0]}（{n} 篇報導）", min(1, n / 30),
            None if violent else f"新聞說 {place.split(',')[0]} 那邊在{what}",
            [], {"cameo_root": root, "articles": n, "tone": round(float(r[34] or 0), 1)}, r[60])

WIKI_COUNTRIES = {"TW": ("台灣", 23.7, 121.0), "JP": ("日本", 36.2, 138.3), "KR": ("韓國", 36.5, 127.9),
                  "VN": ("越南", 16.0, 107.8), "TH": ("泰國", 15.1, 101.0), "PH": ("菲律賓", 12.9, 121.8),
                  "ID": ("印尼", -2.5, 117.8), "IN": ("印度", 22.0, 79.0), "US": ("美國", 39.5, -98.4),
                  "MX": ("墨西哥", 23.6, -102.5), "BR": ("巴西", -10.8, -52.9), "GB": ("英國", 54.0, -2.0),
                  "DE": ("德國", 51.2, 10.4), "FR": ("法國", 46.6, 2.4), "ES": ("西班牙", 40.2, -3.6),
                  "IT": ("義大利", 42.8, 12.6), "TR": ("土耳其", 39.0, 35.2), "EG": ("埃及", 26.6, 30.8),
                  "NG": ("奈及利亞", 9.6, 8.1), "AU": ("澳洲", -25.7, 134.5)}

MAIN_PAGES = {"Main_Page", "-", "首页", "首頁", "メインページ", "Hauptseite", "Wikipédia", "Trang_Chính", "الصفحة_الرئيسة",
              "Заглавная_страница", "Página_principal", "Pagina_principale", "Accueil_principal", "Strona_główna",
              "Halaman_Utama", "หน้าหลัก", "Ana_Sayfa", "Hoofdpagina", "Huvudsida", "Portada", "Kezdőlap", "Hlavní_strana"}
BLOCK = ("beeg", "xxx", "porn", "xvideos", "xnxx", "onlyfans", "xhamster", "sex", "セックス", "av女優", "hentai")

def wiki():
    day = (NOW - dt.timedelta(days=2)).strftime("%Y/%m/%d")
    ok = 0
    for cc, (zh, lat, lon) in WIKI_COUNTRIES.items():
        try:
            d = get(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top-per-country/{cc}/all-access/{day}")
        except Exception:
            continue
        arts = [a for a in d["items"][0]["articles"]
                if ":" not in a["article"] and a["article"] not in MAIN_PAGES and "Wikipedia" not in a["article"]
                and not any(b in a["article"].lower() for b in BLOCK)]
        seen_a = set()
        arts = [a for a in arts if not (a["article"] in seen_a or seen_a.add(a["article"]))][:3]
        for i, a in enumerate(arts):
            name = a["article"].replace("_", " ")
            add("wiki", f"{cc}{day}{i}", dt.datetime.strptime(day, "%Y/%m/%d").replace(tzinfo=dt.timezone.utc),
                lat + (i - 1) * 1.2, lon + (i - 1) * 1.2, zh, cc, "people", "attention",
                f"{zh}的人在查：{name}", 0.6 - i * 0.15, f"{zh}的人最近很多在查「{name}」",
                [], {"rank": a.get("rank"), "project": a.get("project")},
                f"https://{a.get('project', 'en.wikipedia')}.org/wiki/{a['article']}")
        ok += 1
        time.sleep(0.3)
    if not ok:
        raise RuntimeError("no country returned data")

for name, fn in [("usgs", usgs), ("jma", jma), ("gdacs", gdacs), ("eonet", eonet), ("gvp", gvp), ("ll2", ll2),
                 ("swpc", swpc), ("taipower", taipower), ("gdelt", gdelt), ("wiki", wiki)]:
    run(name, fn)

signals.sort(key=lambda s: s["t"], reverse=True)
feed = {
    "schema": "murr/feed@0",
    "generated": iso(NOW),
    "topics": ["earth", "weather", "fire", "space", "energy", "transport", "economy", "people", "nature", "tech", "gov"],
    "sources": {k: SOURCES[k] for k in sorted(used)},
    "errors": errors,
    "count": len(signals),
    "signals": signals,
}
os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "latest.json"), "w", encoding="utf-8") as f:
    json.dump(feed, f, ensure_ascii=False, separators=(",", ":"))

# daily history: merge today's signals by id
day_path = os.path.join(OUT, "days", NOW.strftime("%Y-%m-%d") + ".json")
os.makedirs(os.path.dirname(day_path), exist_ok=True)
old = {}
if os.path.exists(day_path):
    with open(day_path, encoding="utf-8") as f:
        old = {s["id"]: s for s in json.load(f)}
for s in signals:
    old.setdefault(s["id"], s)
with open(day_path, "w", encoding="utf-8") as f:
    json.dump(list(old.values()), f, ensure_ascii=False, separators=(",", ":"))

print(f"{len(signals)} signals from {sorted(used)}; errors: {errors}")
if not signals:
    sys.exit(1)
