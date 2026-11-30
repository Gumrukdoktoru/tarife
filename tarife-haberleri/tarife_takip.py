#!/usr/bin/env python3
"""Tarife haberleri takip betiği.

sources.json'daki her kaynağı indirir, öğeleri (RSS girdileri, JSON kayıtları,
HTML bağlantıları) çıkarır ve önceki çalıştırmayla karşılaştırır.
Yeni öğeler data/runs/YYYY-MM-DD.json dosyasına, kalıcı durum data/state.json'a yazılır.

Kullanım:  python3 tarife_takip.py [--only id1,id2] [--date YYYY-MM-DD]
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
STATE_FILE = DATA / "state.json"
RUNS = DATA / "runs"
MAX_SEEN = 3000          # kaynak başına saklanan görülmüş öğe sayısı
MAX_NEW_PER_SOURCE = 25  # bültende kaynak başına en fazla yeni öğe

# Not: UA'ya özel etiket eklemeyin; bazı devlet güvenlik duvarları (ör. Kanada) bağlantıyı kesiyor.
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36")

# Yüksek hacimli kaynaklar için anahtar kelimeler (çok dilli)
KEYWORDS = re.compile("|".join([
    r"tarif", r"tariff", r"customs dut", r"\bdut(y|ies)\b", r"anti-?dumping", r"countervail",
    r"safeguard", r"classification", r"nomenclature", r"harmoni[sz]ed system", r"\bHS\b",
    r"\bCN\b code", r"rules? of origin", r"preferential", r"quota", r"section 23[12]", r"section 301",
    r"\bimport(s|ed|ing|ation)?\b", r"export control", r"trade remed", r"retaliat", r"\bFTA\b", r"free trade",
    r"zoll", r"arancel", r"aduan", r"derechos? (de importaci|arancel|antidumping|compensator)", r"antidumping", r"salvaguard", r"reglas? de origen",
    r"bea masuk", r"pabean", r"kepabeanan", r"\bduti\b", r"kastam",
    r"关税", r"海关", r"反倾销", r"관세", r"関税", r"thuế", r"hải quan",
]), re.I)

# Gürültü: ziyaretçi sayaçları, tarih/saat damgaları, oturum kimlikleri
NOISE_TEXT = re.compile(
    r"(visitor|ziyaret|hit counter|page views|last updated|son güncelleme|"
    r"cookie|çerez|skip to|javascript|sign in|log ?in|share|print|facebook|twitter|"
    r"linkedin|youtube|instagram|whatsapp|rss|subscribe|back to top)", re.I)
GENERIC_LINK = re.compile(r"(read more|more|continuar leyendo|leer m[aá]s|ver m[aá]s|selengkapnya|baca selengkapnya|weiterlesen|mehr|en savoir plus|lire la suite|devam[ıi]n[ıi] oku|详细|更多|자세히|詳細)\W*", re.I)
NOISE_URL = re.compile(r"(sessionid|jsessionid|sid=|utm_|#|javascript:|mailto:|tel:)", re.I)


def ca_bundle():
    for k in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
        if os.environ.get(k) and Path(os.environ[k]).exists():
            return os.environ[k]
    p = Path("/root/.ccr/ca-bundle.crt")
    return str(p) if p.exists() else True


SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA, "Accept-Language": "en,tr;q=0.8,*;q=0.5"})
VERIFY = ca_bundle()


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def item_key(link, title):
    base = link or ""
    if not base:
        base = "t:" + title.lower()
    return hashlib.sha1(base.encode("utf-8", "ignore")).hexdigest()[:16]


def parse_rss(content, src):
    feed = feedparser.parse(content)
    out = []
    for e in feed.entries:
        title = norm(e.get("title"))
        link = e.get("link", "")
        date = e.get("published") or e.get("updated") or ""
        summary = norm(BeautifulSoup(e.get("summary", ""), "html.parser").get_text(" "))[:300]
        out.append({"title": title, "link": link, "date": date, "summary": summary})
    if not out and not feed.entries and feed.bozo:
        raise ValueError(f"RSS ayrıştırılamadı: {feed.bozo_exception}")
    return out


def parse_json(content, src):
    data = json.loads(content)
    items = data
    for part in (src.get("json_items") or "").split("."):
        if part and isinstance(items, dict):
            items = items.get(part, [])
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        title = " – ".join(norm(str(it.get(f, ""))) for f in src.get("json_title", ["title"]) if it.get(f))
        link = it.get("url") or it.get("link") or ""
        if not link and src["id"] == "us-cross" and it.get("rulingNumber"):
            link = f"https://rulings.cbp.gov/ruling/{it['rulingNumber']}"
        out.append({"title": title, "link": link, "date": str(it.get("rulingDate") or it.get("date") or ""), "summary": ""})
    return out


def parse_html(content, src, final_url):
    items, h = _parse_html(content, src, final_url, strip_chrome=True)
    if not items:
        items, _ = _parse_html(content, src, final_url, strip_chrome=False)
    return items, h


def _parse_html(content, src, final_url, strip_chrome=True):
    if b"<\\/a>" in content:  # JS içine gömülü kaçışlı HTML (ör. gob.mx)
        content = content.replace(b"\\/", b"/").replace(b'\\"', b'"').replace(b"\\n", b"\n")
    soup = BeautifulSoup(content, "html.parser")
    drop = ["script", "style", "noscript"] + (["header", "footer", "nav", "form", "aside"] if strip_chrome else [])
    for tag in soup(drop):
        tag.decompose()
    body = soup.body or soup
    main = soup.find("main") or soup.find(attrs={"role": "main"}) or body
    if len(main.find_all("a", href=True)) < 5:  # ana bölüm çok küçükse tüm gövdeyi kullan
        main = body
    out, seen = [], set()
    host = urlparse(final_url).hostname or ""
    for a in main.find_all("a", href=True):
        text = norm(a.get_text(" "))
        if GENERIC_LINK.fullmatch(text):
            par = a
            for _ in range(4):
                par = par.parent
                if par is None:
                    break
                h = par.find(["h1", "h2", "h3", "h4", "h5", "strong"])
                if h and len(norm(h.get_text(" "))) >= 12:
                    text = norm(h.get_text(" "))
                    break
        href = a["href"].strip()
        if len(text) < 12 or NOISE_TEXT.search(text) or NOISE_URL.search(href):
            continue
        if re.fullmatch(r"[\d\s.,:/-]+", text):  # yalnızca sayı/tarih
            continue
        link = urljoin(final_url, href)
        lh = urlparse(link).hostname or ""
        # Yabancı alan adlarını (sosyal medya vb.) at, PDF'leri tut
        if lh and host and lh.split(".")[-2:] != host.split(".")[-2:] and not link.lower().endswith(".pdf"):
            continue
        k = (link, text)
        if k in seen:
            continue
        seen.add(k)
        out.append({"title": text[:250], "link": link, "date": "", "summary": ""})
    text = norm(main.get_text(" "))
    text = re.sub(r"\d{1,3}(?:[.,]\d{3})+|\b\d{5,}\b", "", text)  # sayaç gürültüsü
    return out, hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()


class Resp:
    def __init__(self, status, content, url, ctype):
        self.status_code, self.content, self.url = status, content, url
        self.headers = {"content-type": ctype}
        self.text = content.decode("utf-8", "replace")


def curl_get(url, ua="Mozilla/5.0", extra=()):
    """requests'in TLS parmak izini reddeden sunucular için curl ile yedek indirme."""
    marker = "\n__CURLMETA__"
    cmd = ["curl", "-sSL", "--compressed", "-m", "90", *extra, "-A", ua, "-w", marker + "%{http_code} %{url_effective} %{content_type}", url]
    if isinstance(VERIFY, str):
        cmd[1:1] = ["--cacert", VERIFY]
    p = subprocess.run(cmd, capture_output=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError("curl: " + p.stderr.decode(errors="replace").strip()[:180])
    body, _, meta = p.stdout.rpartition(marker.encode())
    code, eff, *ct = meta.decode(errors="replace").split(" ", 2)
    return Resp(int(code), body, eff, ct[0] if ct else "")


def get(url):
    url = re.sub(r"^http://", "https://", url)  # proxy yalnızca HTTPS geçiriyor
    try:
        r = SESSION.get(url, timeout=60, verify=VERIFY, allow_redirects=True)
        if r.status_code not in (403, 429, 503):
            return r
    except requests.exceptions.SSLError:
        raise
    except (requests.ConnectionError, requests.Timeout):
        pass
    last = None
    for ua, extra in (("Mozilla/5.0", ()), ("Mozilla/5.0", ("--http1.1",)), (UA, ("--http1.1",))):
        try:
            r = curl_get(url, ua, extra)
            if r.status_code < 400:
                return r
            last = r
        except RuntimeError as e:
            last = e
    if isinstance(last, Exception):
        raise last
    return last


def fetch(src):
    res = {"id": src["id"], "status": "ok", "error": "", "items": [], "text_hash": "", "http": None}
    try:
        r = get(src["url"])
        res["http"] = r.status_code
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}")
        ctype = r.headers.get("content-type", "")
        kind = src.get("type", "html")
        if kind == "rss" or "xml" in ctype and kind != "html":
            res["items"] = parse_rss(r.content, src)
        elif kind == "json" or "json" in ctype:
            res["items"] = parse_json(r.text, src)
        elif "pdf" in ctype:
            res["text_hash"] = hashlib.sha1(r.content).hexdigest()
        else:
            res["items"], res["text_hash"] = parse_html(r.content, src, r.url)
            if not res["items"] and len(r.text) < 3000:
                res["status"] = "js"  # içerik JS ile yükleniyor olabilir
        if src.get("filter"):
            res["items"] = [i for i in res["items"] if KEYWORDS.search(i["title"] + " " + i["summary"])]
    except Exception as e:  # noqa: BLE001
        res["status"] = "error"
        res["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="virgülle ayrılmış kaynak kimlikleri")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    args = ap.parse_args()

    sources = json.loads((ROOT / "sources.json").read_text("utf-8"))["sources"]
    if args.only:
        wanted = set(args.only.split(","))
        sources = [s for s in sources if s["id"] in wanted]

    DATA.mkdir(exist_ok=True)
    RUNS.mkdir(exist_ok=True)
    state = json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists() else {}

    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(fetch, sources))

    run = {"date": args.date, "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "sources": []}
    for src, res in zip(sources, results):
        st = state.setdefault(src["id"], {"seen": [], "text_hash": "", "first_seen": args.date,
                                         "last_ok": None, "fail_streak": 0})
        entry = {k: src.get(k) for k in ("id", "economy", "name", "url", "lang", "limited")}
        entry.update(status=res["status"], error=res["error"], http=res["http"], new=[], changed=False,
                     baseline=not st["seen"] and not st["text_hash"], item_count=len(res["items"]))
        if res["status"] == "error":
            st["fail_streak"] += 1
            entry["fail_streak"] = st["fail_streak"]
        else:
            st["fail_streak"] = 0
            st["last_ok"] = args.date
            seen = set(st["seen"])
            fresh = []
            for it in res["items"]:
                k = item_key(it["link"], it["title"])
                if k not in seen:
                    fresh.append(it)
                    seen.add(k)
                    st["seen"].append(k)
            st["seen"] = st["seen"][-MAX_SEEN:]
            if not entry["baseline"]:
                entry["new"] = fresh[:MAX_NEW_PER_SOURCE]
                entry["new_total"] = len(fresh)
                entry["changed"] = bool(res["text_hash"] and st["text_hash"] and res["text_hash"] != st["text_hash"])
            else:
                entry["sample"] = res["items"][:5]
            if res["text_hash"]:
                st["text_hash"] = res["text_hash"]
        run["sources"].append(entry)

    out = RUNS / f"{args.date}.json"
    out.write_text(json.dumps(run, ensure_ascii=False, indent=1), "utf-8")
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False), "utf-8")

    ok = sum(1 for s in run["sources"] if s["status"] == "ok")
    new = sum(len(s["new"]) for s in run["sources"])
    print(f"{ok}/{len(run['sources'])} kaynak erişildi, {new} yeni öğe -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
