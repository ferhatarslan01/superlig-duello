"""Haber toplayici (DENEME MODU): RSS kaynaklarindan dort buyuklerle ilgili haberleri toplar, tekillestirir, siniflandirir
ve onay kuyrugu icin taslak tweet uretir. HICBIR SEY PAYLASMAZ.

  python haber.py             kuyrugu guncelle ve ozetle (out/haber_kuyruk.json)
  python haber.py --saat 6    son N saatin haberleri

Kaynaklar yalnizca herkese acik RSS'lerdir; haberin metni kopyalanmaz, taslak = baslik + kaynak adi + baglanti.
"""
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import fotograf

OUT = Path(__file__).parent / "out"
KUYRUK = OUT / "haber_kuyruk.json"
KAYNAKLAR = [("A Spor", "https://www.aspor.com.tr/rss/futbol.xml"),
             ("Fotomaç", "https://www.fotomac.com.tr/rss/anasayfa.xml"),
             ("Sabah Spor", "https://www.sabah.com.tr/rss/spor.xml")]
TAKIMLAR = {"galatasaray": ("galatasaray", "gs"), "fenerbahce": ("fenerbahce", "fb"),
            "besiktas": ("besiktas", "bjk"), "trabzonspor": ("trabzonspor", "ts")}
ETIKET = {"galatasaray": "#Galatasaray", "fenerbahce": "#Fenerbahçe", "besiktas": "#Beşiktaş", "trabzonspor": "#Trabzonspor"}
DURAK = {"ve", "ile", "icin", "bir", "bu", "da", "de", "mi", "mu", "ne", "son", "dakika", "flas", "haber", "gundem"}

# siniflandirma: (tur, anahtar kelimeler); ilk eslesen kazanir
TURLER = [
    ("resmi-transfer", ("resmen", "imzayi atti", "imza atti", "KAP'a bildirdi", "kap a bildirdi", "bonservis")),
    ("sakatlik", ("sakatlandi", "sakatlik", "ameliyat", "sezonu kapatti")),
    ("aciklama", ("acikladi", "konustu", "aciklamalar", "dedi ki", "mesaj")),
    ("transfer-iddiasi", ("transfer", "gundemde", "istiyor", "gozunu dikti", "yakin takip", "iddia", "teklif")),
]
TIKLAMA = ("sok", "bomba", "inanilmaz", "olay", "flas", "bakin", "kimse beklemiyordu", "herkes sasirdi")


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "StatDuelHaber/1.0"}), timeout=25) as r:
        return r.read()


def temizle(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def toplam():
    sonuc = []
    for ad, url in KAYNAKLAR:
        try:
            kok = ET.fromstring(_get(url))
        except Exception as e:
            print(f"{ad}: okunamadi ({e})", file=sys.stderr)
            continue
        for it in kok.iter("item"):
            try:
                zaman = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc)
            except Exception:
                continue
            sonuc.append({"kaynak": ad, "baslik": temizle(it.findtext("title")), "link": (it.findtext("link") or "").strip(),
                          "zaman": zaman.isoformat(), "ozet": temizle(it.findtext("description"))[:200]})
    return sonuc


def takimlar(h):
    m = fotograf.norm(h["baslik"] + " " + h["ozet"])
    kel = set(m.split())
    return [t for t, ks in TAKIMLAR.items() if any((k in kel if len(k) <= 3 else k in m) for k in ks)]


def tur(h):
    m = fotograf.norm(h["baslik"])
    for ad, ks in TURLER:
        if any(fotograf.norm(k) in m for k in ks):
            return ad
    return "diger"


def kume(baslik):
    return {k for k in fotograf.norm(baslik).split() if len(k) > 2 and k not in DURAK}


def benzer(a, b):
    return len(a & b) / max(1, min(len(a), len(b))) >= 0.6


def kumele(haberler):
    kumeler = []
    for h in sorted(haberler, key=lambda x: x["zaman"]):
        k = kume(h["baslik"])
        for c in kumeler:
            if benzer(k, c["kelimeler"]):
                c["haberler"].append(h)
                c["kelimeler"] |= k
                break
        else:
            kumeler.append({"kelimeler": set(k), "haberler": [h]})
    return kumeler


def taslak(c):
    ilk = c["haberler"][0]
    t = c["takimlar"]
    etiket = " ".join(ETIKET[x] for x in t)
    kaynaklar = sorted({h["kaynak"] for h in c["haberler"]})
    simge = {"resmi-transfer": "✅ RESMİ", "sakatlik": "🩺 SAKATLIK", "aciklama": "🎙 AÇIKLAMA",
             "transfer-iddiasi": "🔄 TRANSFER İDDİASI"}.get(c["tur"], "📰 HABER")
    return "\n\n".join([simge, ilk["baslik"], f"Kaynak: {', '.join(kaynaklar)}", f"{etiket} #SüperLig"])


def calistir(saat=24):
    sinir = datetime.now(timezone.utc) - timedelta(hours=saat)
    hepsi = [h for h in toplam() if datetime.fromisoformat(h["zaman"]) >= sinir]
    ilgili = []
    for h in hepsi:
        t = takimlar(h)
        if t:
            h["takim"] = t
            ilgili.append(h)
    sonuc = []
    for c in kumele(ilgili):
        ilk = c["haberler"][0]
        c["takimlar"] = sorted({x for h in c["haberler"] for x in h["takim"]})
        c["tur"] = tur(ilk)
        c["tiklama"] = any(k in fotograf.norm(ilk["baslik"]) for k in TIKLAMA)
        c["kaynak_sayisi"] = len({h["kaynak"] for h in c["haberler"]})
        # resmi gorunen haber tek kaynaktaysa dogrulanmamis say: kuyrukta ama otomatik ADAY degil
        # Karar (kullanici): yalniz cok kaynakli resmi haber paylasima aday olur; gerisi elenir.
        c["durum"] = ("oto-aday" if c["tur"] == "resmi-transfer" and c["kaynak_sayisi"] >= 2 and not c["tiklama"] else
                      "elendi-tiklama" if c["tiklama"] else
                      "elendi-tek-kaynak" if c["tur"] == "resmi-transfer" else "elendi-resmi-degil")
        c["taslak"] = taslak(c)
        sonuc.append({k: v for k, v in c.items() if k != "kelimeler"})
    OUT.mkdir(exist_ok=True)
    KUYRUK.write_text(json.dumps(sonuc, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(hepsi), sonuc


GORULEN = OUT / "haber_gorulen.json"
LOG = OUT / "haber_deneme.log"
ARALIK = 600


def izle(dakika):
    """Deneme izleme: yeni 'oto-aday' konulari kart olarak out/haber/ altina yazar ve loglar. Gonderme kodu YOKTUR."""
    import time
    import kart_haber
    gorulen = set(json.loads(GORULEN.read_text(encoding="utf-8"))) if GORULEN.exists() else set()
    bitis = time.time() + dakika * 60
    (OUT / "haber").mkdir(parents=True, exist_ok=True)
    while time.time() < bitis:
        try:
            _, sonuc = calistir(48)
            for c in sonuc:
                if c["durum"] != "oto-aday":
                    continue
                anahtar = "|".join(sorted(kume(c["haberler"][0]["baslik"])))
                if anahtar in gorulen:
                    continue
                gorulen.add(anahtar)
                yol = kart_haber.ciz(c, OUT / "haber" / f"{datetime.now():%Y%m%d_%H%M%S}.png")
                with LOG.open("a", encoding="utf-8") as f:
                    f.write(f"[{datetime.now():%d.%m %H:%M}] [DENEME, gönderilmedi] {c['kaynak_sayisi']} kaynak\n{c['taslak']}\nKART: {yol}\n-----\n")
            GORULEN.write_text(json.dumps(sorted(gorulen)), encoding="utf-8")
        except Exception as e:
            print("hata:", e, file=sys.stderr)
        time.sleep(ARALIK)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--izle" in sys.argv:
        izle(float(sys.argv[sys.argv.index("--dakika") + 1]) if "--dakika" in sys.argv else 1440)
        sys.exit()
    saat = float(sys.argv[sys.argv.index("--saat") + 1]) if "--saat" in sys.argv else 24
    n, s = calistir(saat)
    print(f"{n} haber tarandi, dort buyukle ilgili {sum(len(c['haberler']) for c in s)}, tekillestirilmis {len(s)} konu\n")
    from collections import Counter
    print("durumlar:", dict(Counter(c["durum"] for c in s)), "\n")
    for c in s:
        if c["durum"] == "oto-aday":
            print(f"[{c['durum']}] {c['tur']} · {c['kaynak_sayisi']} kaynak · {','.join(c['takimlar'])}\n{c['taslak']}\n")
