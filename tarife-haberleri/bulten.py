#!/usr/bin/env python3
"""Günlük Türkçe tarife bülteni üretir.

data/runs/<tarih>.json dosyasını okur, bulten/<tarih>.md yazar ve bulten/README.md arşiv dizinini günceller.
Kullanım:  python3 bulten.py [YYYY-MM-DD]
"""
import json
import sys
from collections import OrderedDict
from pathlib import Path

from tarife_takip import KEYWORDS

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "data" / "runs"
OUT = ROOT / "bulten"

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
         "Eylül", "Ekim", "Kasım", "Aralık"]


def tr_date(iso):
    try:
        y, m, d = iso.split("-")
        return f"{int(d)} {AYLAR[int(m) - 1]} {y}"
    except Exception:  # noqa: BLE001
        return iso


def md_link(item):
    title = (item.get("title") or "(başlıksız)").replace("[", "(").replace("]", ")").replace("|", "/")
    star = "⭐ " if KEYWORDS.search(title + " " + item.get("summary", "")) else ""
    return f"{star}[{title}]({item['link']})" if item.get("link") else star + title


def build(date):
    run = json.loads((RUNS / f"{date}.json").read_text("utf-8"))
    srcs = run["sources"]
    ok = [s for s in srcs if s["status"] != "error"]
    err = [s for s in srcs if s["status"] == "error"]
    baseline = [s for s in ok if s.get("baseline")]
    with_new = [s for s in ok if s.get("new")]
    changed = [s for s in ok if s.get("changed") and not s.get("new")]
    total_new = sum(s.get("new_total", len(s.get("new", []))) for s in with_new)
    first_run = len(baseline) > len(ok) / 2

    L = [f"# Tarife Haberleri Bülteni – {tr_date(date)}", ""]
    L.append(f"**{len(ok)}/{len(srcs)}** kaynağa erişildi · **{total_new}** yeni duyuru · "
             f"**{len(changed)}** sayfada içerik değişikliği · **{len(err)}** kaynağa erişilemedi")
    L.append("")
    L.append("⭐ = tarife, gümrük vergisi, damping, menşe, sınıflandırma vb. anahtar kelime içeriyor.")
    L.append("")

    if first_run:
        L += ["> **İlk tarama.** Bu çalıştırma karşılaştırma için temel (baseline) kaydı oluşturdu. "
              "Yarından itibaren yalnızca yeni yayımlanan duyurular listelenecek. "
              "Aşağıda kaynaklardaki güncel tarife ile ilgili başlıklar yer alıyor.", ""]

    def by_economy(items):
        g = OrderedDict()
        for s in items:
            g.setdefault(s["economy"], []).append(s)
        return g

    if with_new:
        L += ["## Yeni duyurular", ""]
        for eco, ss in by_economy(with_new).items():
            L += [f"### {eco}", ""]
            for s in ss:
                more = s.get("new_total", 0) - len(s["new"])
                L.append(f"**{s['name']}**" + (f" (+{more} daha)" if more > 0 else ""))
                L.append("")
                # Anahtar kelimeli olanlar önce
                for it in sorted(s["new"], key=lambda i: not KEYWORDS.search(i["title"])):
                    L.append(f"- {md_link(it)}" + (f" — _{it['date'][:16]}_" if it.get("date") else ""))
                L.append("")
    elif not first_run:
        L += ["## Yeni duyurular", "", "Bugün izlenen kaynaklarda yeni duyuru tespit edilmedi.", ""]

    if first_run:
        L += ["## Kaynaklardaki güncel tarife başlıkları", ""]
        for eco, ss in by_economy(baseline).items():
            rows = []
            for s in ss:
                hits = [i for i in s.get("sample", []) if KEYWORDS.search(i["title"] + " " + i.get("summary", ""))][:3]
                for it in hits:
                    rows.append(f"- {md_link(it)} · _{s['name']}_")
            if rows:
                L += [f"### {eco}", ""] + rows + [""]

    if changed:
        L += ["## İçeriği değişen sayfalar", "",
              "Yeni bağlantı yok ama sayfa metni değişti; kontrol etmeye değer olabilir:", ""]
        for s in changed:
            L.append(f"- [{s['name']}]({s['url']}) — {s['economy']}")
        L.append("")

    if err:
        L += ["## Erişilemeyen kaynaklar", "", "| Ülke | Kaynak | Sorun | Ardışık gün |", "|---|---|---|---|"]
        for s in sorted(err, key=lambda x: x["economy"]):
            why = s.get("limited") or s["error"]
            L.append(f"| {s['economy']} | [{s['name']}]({s['url']}) | {why.replace('|', '/')[:120]} | {s.get('fail_streak', 1)} |")
        L.append("")
        long_fail = [s for s in err if s.get("fail_streak", 0) >= 7 and not s.get("limited")]
        if long_fail:
            L += ["> ⚠️ 7 gündür erişilemeyen kaynaklar (URL değişmiş olabilir): "
                  + ", ".join(s["name"] for s in long_fail), ""]

    if date[5:7] == "01":
        L += ["> 🗓️ **Ocak bakımı:** Yıl içeren URL'leri güncelleyin (Kanada Gazette, Şili, Peru, Meksika).", ""]

    L += ["---", f"_Oluşturulma: {run['generated']} UTC · kaynak listesi: `sources.json`_"]

    OUT.mkdir(exist_ok=True)
    path = OUT / f"{date}.md"
    path.write_text("\n".join(L) + "\n", "utf-8")

    # Arşiv dizini
    files = sorted((p for p in OUT.glob("*.md") if p.name != "README.md"), reverse=True)
    idx = ["# Bülten arşivi", ""] + [f"- [{tr_date(p.stem)}]({p.name})" for p in files]
    (OUT / "README.md").write_text("\n".join(idx) + "\n", "utf-8")
    print(f"Bülten yazıldı: {path.relative_to(ROOT)} ({total_new} yeni duyuru)")
    return path


if __name__ == "__main__":
    if len(sys.argv) > 1:
        d = sys.argv[1]
    else:
        d = max(p.stem for p in RUNS.glob("*.json"))
    build(d)
