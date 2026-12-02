#!/usr/bin/env python3
"""Robô do Calcio Hub: atualiza data/live.json com placares, tabelas e manchetes.

Roda no GitHub Actions (ver .github/workflows/update.yml). Usa só a biblioteca
padrão do Python. Fontes: endpoints públicos da ESPN (placar, tabela) e feeds
RSS (apenas título, link e data; nenhuma imagem ou texto completo).

Regras de segurança dos dados:
- cada seção só é trocada se o dado novo passar na validação;
- se uma fonte falhar, a seção anterior é mantida;
- o arquivo só é regravado quando o conteúdo muda (ou a cada 6 h, como sinal de vida).
"""
import json, os, re, sys, time, unicodedata, hashlib
import urllib.request, urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = os.path.join(ROOT, "data", "live.json")
DEBUG = os.path.join(ROOT, "data", "debug.json")
UA = "Mozilla/5.0 (CalcioHub bot; +https://github.com)"
NOW = datetime.now(timezone.utc)
LOG = {"startedAt": NOW.isoformat(timespec="seconds"), "sources": {}}

ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/{lg}/scoreboard"
ESPN_STAND = "https://site.api.espn.com/apis/v2/sports/soccer/{lg}/standings"
ESPN_NEWS = "https://site.api.espn.com/apis/site/v2/sports/soccer/{lg}/news?limit=30"

# Temporada europeia: agosto a junho
SEASON_START = datetime(NOW.year if NOW.month >= 7 else NOW.year - 1, 7, 15, tzinfo=timezone.utc)
SEASON_END = SEASON_START.replace(year=SEASON_START.year + 1, month=7, day=1)

CLUBS = {
    "ata": ["atalanta"], "bol": ["bologna"], "cag": ["cagliari"], "com": ["como", "como 1907"],
    "fio": ["fiorentina", "acf fiorentina"], "fro": ["frosinone"], "gen": ["genoa"],
    "int": ["internazionale", "inter", "inter milan", "fc internazionale milano"],
    "juv": ["juventus"], "laz": ["lazio", "ss lazio"], "lec": ["lecce", "us lecce"],
    "mil": ["ac milan", "milan"], "mon": ["monza", "ac monza"], "nap": ["napoli", "ssc napoli"],
    "par": ["parma", "parma calcio"], "rom": ["as roma", "roma"], "sas": ["sassuolo", "us sassuolo"],
    "tor": ["torino"], "udi": ["udinese"], "ven": ["venezia"],
}

PT = {  # nomes em português para a exibição
    "Bayern Munich": "Bayern de Munique", "Internazionale": "Inter", "AC Milan": "Milan", "AS Roma": "Roma",
    "Atletico Madrid": "Atlético de Madrid", "Atlético Madrid": "Atlético de Madrid", "Barcelona": "Barcelona",
    "Sporting CP": "Sporting", "Bayer Leverkusen": "Leverkusen", "Paris Saint-Germain": "PSG",
    "Club Brugge": "Club Brugge", "AEK Athens": "AEK Atenas", "Tottenham Hotspur": "Tottenham",
    "Real Betis": "Real Betis", "Borussia Dortmund": "Borussia Dortmund", "Olympiacos": "Olympiacos",
}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


ALIAS = {}
for k, names in CLUBS.items():
    for n in names:
        ALIAS[norm(n)] = k


def club_key(name):
    n = norm(name)
    if n in ALIAS:
        return ALIAS[n]
    for strip in ("fc ", "ac ", "as ", "ss ", "ssc ", "us ", "acf "):
        if n.startswith(strip) and n[len(strip):] in ALIAS:
            return ALIAS[n[len(strip):]]
    for suf in (" fc", " calcio", " 1907", " 1913"):
        if n.endswith(suf) and n[: -len(suf)] in ALIAS:
            return ALIAS[n[: -len(suf)]]
    return None


def get(url, tag, kind="json", timeout=25):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        LOG["sources"][tag] = {"ok": True, "bytes": len(raw), "ms": int((time.time() - t0) * 1000)}
        return json.loads(raw) if kind == "json" else raw
    except Exception as e:  # noqa: BLE001
        LOG["sources"][tag] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
        return None


# ----------------------------- jogos -----------------------------
def parse_event(ev):
    try:
        comp = ev["competitions"][0]
        cs = comp["competitors"]
        home = next(c for c in cs if c.get("homeAway") == "home")
        away = next(c for c in cs if c.get("homeAway") == "away")
        st = ev.get("status") or comp.get("status") or {}
        state = (st.get("type") or {}).get("state", "pre")
        hn = (home.get("team") or {}).get("displayName") or (home.get("team") or {}).get("name")
        an = (away.get("team") or {}).get("displayName") or (away.get("team") or {}).get("name")
        hid, aid = str((home.get("team") or {}).get("id")), str((away.get("team") or {}).get("id"))
        m = {"id": str(ev.get("id")), "date": ev.get("date"), "st": state,
             "h": {"k": club_key(hn), "n": PT.get(hn, hn)}, "a": {"k": club_key(an), "n": PT.get(an, an)}}
        if state in ("in", "post"):
            m["hs"], m["as"] = int(float(home.get("score") or 0)), int(float(away.get("score") or 0))
            if state == "in":
                m["clock"] = (st.get("type") or {}).get("shortDetail") or st.get("displayClock")
        if (st.get("type") or {}).get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED"):
            m["st"], m["note"] = "pre", "Adiado"
        goals = []
        for d in comp.get("details") or []:
            if not d.get("scoringPlay"):
                continue
            who = (d.get("athletesInvolved") or [{}])[0].get("displayName") or "?"
            side = "h" if str((d.get("team") or {}).get("id")) == hid else "a" if str((d.get("team") or {}).get("id")) == aid else None
            goals.append({"p": who, "m": (d.get("clock") or {}).get("displayValue", ""), "s": side,
                          "pk": bool(d.get("penaltyKick")), "og": bool(d.get("ownGoal"))})
        if goals:
            m["g"] = goals
        return m
    except Exception:  # noqa: BLE001
        return None


MODE = {}


def probe_mode(lg):
    """Descobre qual formato de consulta por data a ESPN aceita hoje (fica registrado no debug)."""
    if "m" in MODE:
        return MODE["m"]
    d0, d1 = NOW - timedelta(days=10), NOW + timedelta(days=10)
    tries = [("range100", f"?dates={d0:%Y%m%d}-{d1:%Y%m%d}&limit=100"),
             ("range", f"?dates={d0:%Y%m%d}-{d1:%Y%m%d}"),
             ("day", f"?dates={NOW:%Y%m%d}")]
    for name, q in tries:
        data = get(ESPN.format(lg=lg) + q, f"probe:{name}")
        if data is not None and "events" in data:
            MODE["m"] = name
            LOG["mode"] = name
            return name
    MODE["m"] = None
    LOG["mode"] = None
    return None


def windows(start, end, days):
    d = start
    while d < end:
        e = min(d + timedelta(days=days - 1), end)
        yield d, e
        d = e + timedelta(days=1)


def season_events(lg, tag):
    """Jogos da temporada (modo por intervalo) ou de uma janela recente (modo por dia)."""
    mode = probe_mode("ita.1")
    evs = []
    if mode in ("range100", "range"):
        extra = "&limit=100" if mode == "range100" else ""
        for a, b in windows(SEASON_START, min(SEASON_END, NOW + timedelta(days=60)), 14):
            part = get(ESPN.format(lg=lg) + f"?dates={a:%Y%m%d}-{b:%Y%m%d}{extra}", f"{tag}:{a:%m%d}")
            evs += (part or {}).get("events") or []
    elif mode == "day":
        back = 45 if lg == "ita.1" else 21
        d = NOW - timedelta(days=back)
        while d <= NOW + timedelta(days=21):
            part = get(ESPN.format(lg=lg) + f"?dates={d:%Y%m%d}", f"{tag}:{d:%m%d}", timeout=15)
            evs += (part or {}).get("events") or []
            d += timedelta(days=1)
    out, seen = [], set()
    for ev in evs:
        m = parse_event(ev)
        if m and m["id"] not in seen:
            seen.add(m["id"]); out.append(m)
    out.sort(key=lambda x: x["date"] or "")
    # resumo no debug, sem uma linha por consulta
    keys = [k for k in LOG["sources"] if k.startswith(tag + ":")]
    LOG["sources"][tag] = {"ok": bool(out), "events": len(out), "calls": len(keys),
                           "failed": sum(1 for k in keys if not LOG["sources"][k].get("ok"))}
    for k in keys:
        LOG["sources"].pop(k, None)
    return out


def keep_later(new_fx, old_fx):
    """Mantém jogos futuros já conhecidos que ficaram fora da janela consultada."""
    if MODE.get("m") != "day":
        return new_fx
    edge = (NOW + timedelta(days=21)).isoformat()
    seen = {(f["h"]["n"], f["a"]["n"]) for f in new_fx}
    extra = [f for f in (old_fx or []) if (f.get("date") or "") > edge and (f["h"]["n"], f["a"]["n"]) not in seen]
    return sorted(new_fx + extra, key=lambda f: f.get("date") or "")


def split_games(evs, only_ita=False, past=12, ahead=12):
    if only_ita:
        evs = [e for e in evs if e["h"]["k"] or e["a"]["k"]]
    done = [e for e in evs if e["st"] in ("post", "in")]
    nxt = [e for e in evs if e["st"] == "pre" and (e["date"] or "") >= (NOW - timedelta(hours=3)).isoformat()]
    live = [e for e in evs if e["st"] == "in"]
    res = live + [e for e in reversed(done) if e["st"] == "post"][:past]
    return res, nxt[:ahead]


# ----------------------------- tabelas -----------------------------
def find_entries(o):
    if isinstance(o, dict):
        if isinstance(o.get("entries"), list) and o["entries"] and "team" in o["entries"][0]:
            return o["entries"]
        for v in o.values():
            r = find_entries(v)
            if r:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find_entries(v)
            if r:
                return r
    return None


def stat(e, *names):
    for s in e.get("stats") or []:
        if s.get("name") in names or s.get("type") in names or s.get("abbreviation") in names:
            try:
                return int(float(s.get("value")))
            except (TypeError, ValueError):
                pass
    return None


def standings(lg, tag):
    data = get(ESPN_STAND.format(lg=lg), tag)
    ents = find_entries(data or {})
    if not ents:
        return None
    rows = []
    for e in ents:
        name = (e.get("team") or {}).get("displayName") or (e.get("team") or {}).get("name")
        r = {"n": PT.get(name, name), "k": club_key(name), "pts": stat(e, "points"),
             "j": stat(e, "gamesPlayed"), "w": stat(e, "wins"), "d": stat(e, "ties", "draws"),
             "l": stat(e, "losses"), "gf": stat(e, "pointsFor", "goalsFor"), "ga": stat(e, "pointsAgainst", "goalsAgainst"),
             "rank": stat(e, "rank")}
        if r["pts"] is None:
            return None
        rows.append(r)
    rows.sort(key=lambda r: (r["rank"] or 99, -(r["pts"] or 0)))
    for i, r in enumerate(rows):
        r["pos"] = r.pop("rank") or i + 1
        if r["gf"] is not None and r["ga"] is not None:
            gd = r["gf"] - r["ga"]
            r["gd"] = f"+{gd}" if gd > 0 else str(gd)
    return rows


def forms(evs):
    f = {}
    for e in evs:
        if e["st"] != "post":
            continue
        for side, other in (("h", "a"), ("a", "h")):
            k = e[side]["k"]
            if not k:
                continue
            a, b = e["hs" if side == "h" else "as"], e["as" if side == "h" else "hs"]
            f.setdefault(k, []).append("V" if a > b else "N" if a == b else "P")
    return f


def scorers(evs, keyed=True, top=10):
    c = {}
    for e in evs:
        for g in e.get("g") or []:
            if g.get("og") or not g.get("s"):
                continue
            team = e[g["s"]]
            key = (g["p"], team["k"] if keyed else team["n"])
            c[key] = c.get(key, 0) + 1
    rows = sorted(c.items(), key=lambda x: -x[1])[:top]
    return [{"p": p, ("k" if keyed else "n"): t, "g": n} for (p, t), n in rows], sum(c.values())


# ----------------------------- manchetes -----------------------------
FEEDS = [
    ("Football Italia", "https://football-italia.net/feed/", True),
    ("Gazzetta", "https://www.gazzetta.it/dynamic-feed/rss/section/Calcio.xml", True),
    ("ESPN", "https://www.espn.com/espn/rss/soccer/news", False),
    ("BBC Sport", "https://feeds.bbci.co.uk/sport/football/european/rss.xml", False),
    ("ge", "https://ge.globo.com/rss/ge/futebol/futebol-internacional/", False),
]
KW = [("int", r"\bInter\b|Internazionale|Nerazzurri"), ("mil", r"(?<!Inter )\bMilan\b|Rossoneri"), ("rom", r"\bRoma\b|Giallorossi"),
      ("laz", r"\bLazio\b"), ("juv", r"\bJuventus\b|\bJuve\b"), ("nap", r"\bNapoli\b"), ("ata", r"\bAtalanta\b"),
      ("com", r"\bComo\b"), ("bol", r"\bBologna\b"), ("fio", r"\bFiorentina\b|\bViola\b"), ("tor", r"\bTorino\b"),
      ("gen", r"\bGenoa\b"), ("cag", r"\bCagliari\b"), ("lec", r"\bLecce\b"), ("udi", r"\bUdinese\b"),
      ("sas", r"\bSassuolo\b"), ("par", r"\bParma\b"), ("ven", r"\bVenezia\b"), ("mon", r"\bMonza\b"), ("fro", r"\bFrosinone\b")]
TOPIC = re.compile(r"Serie A|Champions League|Coppa Italia|Azzurri|Italia\b|Italy\b|Europa League|Conference League", re.I)


def headlines():
    items = []
    for src, url, italian in FEEDS:
        raw = get(url, f"rss:{src}", kind="raw", timeout=15)
        if not raw:
            continue
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as e:
            LOG["sources"][f"rss:{src}"]["error"] = f"xml: {e}"
            continue
        for it in root.iter("item"):
            t = re.sub(r"\s+", " ", (it.findtext("title") or "")).strip()
            u = (it.findtext("link") or "").strip()
            if not t or not u.startswith("http"):
                continue
            try:
                d = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc)
            except Exception:  # noqa: BLE001
                d = NOW
            ks = [k for k, rx in KW if re.search(rx, t)]
            if not (italian or ks or TOPIC.search(t)):
                continue
            if d < NOW - timedelta(days=3):
                continue
            items.append({"t": t[:180], "u": u, "src": src, "d": d.isoformat(timespec="minutes"), "ks": ks})
    seen, out = set(), []
    for it in sorted(items, key=lambda x: x["d"], reverse=True):
        key = norm(it["t"])[:60]
        if key in seen:
            continue
        seen.add(key); out.append(it)
    return out[:60]


# ----------------------------- montagem -----------------------------
def main():
    try:
        old = json.load(open(LIVE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        old = {}
    new = json.loads(json.dumps(old))  # cópia
    new.setdefault("ita", {}); new.setdefault("ucl", {}); new.setdefault("leagues", {})
    for s in ("uel", "uecl", "cop"):
        new.setdefault(s, {})

    # Serie A
    evs = season_events("ita.1", "espn:ita.1")
    table = standings("ita.1", "espn:ita.1:table")
    if table and len(table) == 20 and all(r["k"] for r in table):
        fm = forms(evs)
        prev_fm = {r["k"]: r.get("fm") for r in old.get("ita", {}).get("table", [])}
        for r in table:
            seq = fm.get(r["k"], [])
            r["fm"] = "".join(seq[-5:]) if (len(seq) == r["j"] or len(seq) >= 5) else prev_fm.get(r["k"], "")
        new["ita"]["table"] = table
    elif table:
        LOG["warn_table"] = f"tabela da Serie A rejeitada: {len(table)} linhas, sem chave: {[r['n'] for r in table if not r['k']]}"
    if evs:
        res, fx = split_games(evs, past=20, ahead=20)
        if res: new["ita"]["results"] = res
        if fx: new["ita"]["fixtures"] = keep_later(fx, old.get("ita", {}).get("fixtures"))[:20]
        sc, total = scorers(evs)
        gf = sum((r.get("gf") or 0) for r in new["ita"].get("table", []))
        if sc and gf and total >= 0.85 * gf:
            new["ita"]["scorers"] = sc
        else:
            LOG["warn_scorers"] = f"artilharia mantida: {total} gols nos detalhes contra {gf} na tabela"

    # Champions League
    evs = season_events("uefa.champions", "espn:ucl")
    table = standings("uefa.champions", "espn:ucl:table")
    if table and len(table) >= 30:
        new["ucl"]["table"] = [{"pos": r["pos"], "n": r["n"], "pts": r["pts"], "gd": r.get("gd", ""), "k": r["k"]} for r in table]
    if evs:
        res, fx = split_games(evs, only_ita=True, past=10, ahead=8)
        if res: new["ucl"]["results"] = res
        if fx: new["ucl"]["fixtures"] = keep_later(fx, old.get("ucl", {}).get("fixtures"))
        sc, total = scorers(evs, keyed=False)
        if sc and sc[0]["g"] >= max((s["g"] for s in old.get("ucl", {}).get("scorers", [])), default=0):
            for s in sc:
                s["k"] = club_key(s["n"])
            new["ucl"]["scorers"] = sc

    # Europa League, Conference e Coppa Italia
    for key, lg in (("uel", "uefa.europa"), ("uecl", "uefa.europa.conf"), ("cop", "ita.coppa_italia")):
        evs = season_events(lg, f"espn:{lg}")
        if evs:
            res, fx = split_games(evs, only_ita=(key != "cop"), past=8, ahead=8)
            if res: new[key]["results"] = res
            if fx: new[key]["fixtures"] = keep_later(fx, old.get(key, {}).get("fixtures"))

    # Outras ligas
    for code, lg, n, size in (("eng", "eng.1", "Premier League", 20), ("esp", "esp.1", "La Liga", 20),
                              ("ger", "ger.1", "Bundesliga", 18), ("fra", "fra.1", "Ligue 1", 18)):
        t = standings(lg, f"espn:{lg}:table")
        if t and len(t) == size:
            new["leagues"][code] = {"n": n, "j": max(r["j"] or 0 for r in t),
                                    "table": [{"pos": r["pos"], "n": r["n"], "pts": r["pts"], "gd": r.get("gd", ""), "j": r["j"]} for r in t]}

    # Manchetes
    hl = headlines()
    espn_news = get(ESPN_NEWS.format(lg="ita.1"), "espn:news")
    for a in (espn_news or {}).get("articles") or []:
        t, u = a.get("headline"), ((a.get("links") or {}).get("web") or {}).get("href")
        if t and u:
            hl.append({"t": t[:180], "u": u, "src": "ESPN", "d": a.get("published") or NOW.isoformat(),
                       "ks": [k for k, rx in KW if re.search(rx, t)]})
    if len(hl) >= 5:
        hl.sort(key=lambda x: x["d"], reverse=True)
        new["headlines"] = hl[:60]

    # Grava só se mudou (ou como sinal de vida a cada 6 h)
    strip = lambda d: {k: v for k, v in d.items() if k not in ("generatedAt", "checkedAt", "origin")}
    changed = json.dumps(strip(new), sort_keys=True) != json.dumps(strip(old), sort_keys=True)
    try:
        last = datetime.fromisoformat((old.get("checkedAt") or old.get("generatedAt") or "2000-01-01T00:00:00+00:00").replace("Z", "+00:00"))
    except ValueError:
        last = datetime(2000, 1, 1, tzinfo=timezone.utc)
    heartbeat = NOW - last > timedelta(hours=6)
    LOG["changed"], LOG["heartbeat"] = changed, heartbeat
    if changed or heartbeat:
        stamp = NOW.isoformat(timespec="seconds").replace("+00:00", "Z")
        if changed:
            new["generatedAt"] = stamp
        new["checkedAt"], new["origin"] = stamp, "robô GitHub (ESPN + RSS)"
        with open(LIVE, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, separators=(",", ":"))
        with open(DEBUG, "w", encoding="utf-8") as f:
            json.dump(LOG, f, ensure_ascii=False, indent=1)
    print(json.dumps(LOG, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
