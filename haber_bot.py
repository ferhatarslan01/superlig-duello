"""Haber botu (HABER_CANLI=1 ise X'e paylasir, aksi halde yalniz kayit): haberin TAM sayfasini okur, sonucu somut yazan tweet uretir.

Akis: RSS tara -> en az 2 kaynakli konular -> tam sayfa metni -> Gemini "sonuc var mi? tek cumle tweet"
-> filtre (tiklatma/iddia/belirsiz elenir) -> data/haber_deneme.json (gonderilmedi, yalniz kayit).
Canliya alma ayri bir kararla yapilir; bu dosyada gonderme kodu YOKTUR.

  GEMINI_API_KEY ortam degiskeni gerekir.   python haber_bot.py [--saat 12]
"""
import html
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import haber

DATA = Path(__file__).parent / "data"
GORULEN = DATA / "haber_gorulen.json"
DENEME = DATA / "haber_deneme.json"
MODEL = os.environ.get("GEMINI_MODEL") or "gemini-3.1-flash-lite"
YASAK = ("devamı için", "devami icin", "tıklayınız", "tiklayiniz", "iddia", "iddialara göre", "merak ediliyor", "öğrenildi mi")

PROMPT = """Sen bir spor haber editörüsün. Aşağıda aynı konuyla ilgili haber başlığı ve haberin tam metni var.
Görev: haberin SONUCUNU (ne oldu / ne karar verildi / rakam, süre, isim) tek bir Türkçe tweet cümlesinde yaz.
Kurallar:
- Yalnızca metinde açıkça yazan bilgiyi kullan; tahmin ekleme, abartma, "flaş/şok" gibi kelimeler kullanma.
- SADECE erkek futbolu haberi olsun (basketbol, voleybol vb. için sonuc_var=false).
- Kesinleşmiş olay olmalı: resmi imza/ayrılık/sözleşme, sakatlık teşhisi ve süresi, bir kişinin açıklaması (kimin söylediğini yaz), maç/ceza kararı. 'Hazırlanıyor, istiyor, gündemde, ilgileniyor, teklif yapacak' gibi transfer iddia ve planları için sonuc_var=false yaz.
- Metin iddia/dedikodu/belirsizlikten ibaretse ya da sonuç metinde yoksa sonuc_var=false yaz.
- Tweet en fazla 200 karakter olsun, emoji kullanma, "devamı için tıklayın" benzeri ifade yazma.
Yanıtı yalnızca JSON olarak ver: {"sonuc_var": true/false, "tweet": "...", "guven": 0-1}

BAŞLIK: %s

METİN:
%s
"""


def sayfa_metni(url):
    return sayfa_oku(url)[0]


def _gorsel_bul(h, url):
    for kalip in (r'(?is)<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]*content=["\']([^"\']+)',
                  r'(?is)<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og:image|twitter:image)["\']'):
        m = re.search(kalip, h)
        if m:
            g = html.unescape(m.group(1)).strip()
            if g.startswith("//"):
                g = "https:" + g
            elif g.startswith("/"):
                g = "/".join(url.split("/")[:3]) + g
            if g.startswith("http") and not re.search(r"logo|placeholder|default|favicon", g, re.I):
                return g
    return None


def sayfa_oku(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    h = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
    gorsel = _gorsel_bul(h, url)
    h = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", h)
    paragraflar = [haber.temizle(p) for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", h)]
    return "\n".join(p for p in paragraflar if len(p) > 60)[:6000], gorsel


def gemini(prompt):
    anahtar = os.environ["GEMINI_API_KEY"]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={anahtar}"
    govde = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}).encode()
    r = urllib.request.urlopen(urllib.request.Request(url, govde, {"Content-Type": "application/json"}), timeout=60)
    return json.loads(json.loads(r.read())["candidates"][0]["content"]["parts"][0]["text"])


GUNLUK_LIMIT = 8
CALISMA_LIMIT = 2  # bir calismada en fazla bu kadar paylasim


# StatDuel X kanali (Buffer). GitHub'taki BUFFER_CHANNEL_ID gizli degeri eski/yanlis oldugu icin kullanilmaz.
X_KANAL = os.environ.get("HABER_KANAL_ID") or "6b27776301be4a856c831528"


def buffer_gonder(metin, gorsel=None):
    """X kanalina yalniz metin (Buffer, hemen paylas). BUFFER_API_KEY / BUFFER_CHANNEL_ID gerekir."""
    sorgu = """mutation CreatePost($text: String!, $channelId: ChannelId!, $dueAt: DateTime, $assets: [AssetInput!]) {
      createPost(input: {text: $text, channelId: $channelId, schedulingType: automatic, mode: customScheduled, dueAt: $dueAt, assets: $assets}) {
        ... on PostActionSuccess { post { id } }
        ... on MutationError { message }
      }
    }"""
    govde = json.dumps({"query": sorgu, "variables": {"text": metin, "channelId": X_KANAL,
        "dueAt": (datetime.now(timezone.utc) + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        **({"assets": [{"image": {"url": gorsel}}]} if gorsel else {})}}).encode()
    istek = urllib.request.Request("https://api.buffer.com", govde, {
        "Content-Type": "application/json", "Authorization": "Bearer " + os.environ["BUFFER_API_KEY"]})
    yanit = json.load(urllib.request.urlopen(istek, timeout=60))
    if yanit.get("errors"):
        raise RuntimeError(f"Buffer: {yanit['errors']}")
    sonuc = yanit["data"]["createPost"]
    if "message" in sonuc:
        raise RuntimeError("Buffer: " + sonuc["message"])
    return sonuc["post"]["id"]


def sonuc_cikar(c):
    for h in c["haberler"]:
        try:
            metin, gorsel = sayfa_oku(h["link"])
        except Exception as e:
            print("sayfa okunamadi:", h["kaynak"], e, file=sys.stderr)
            continue
        if len(metin) < 300:
            continue
        try:
            j = gemini(PROMPT % (h["baslik"], metin))
        except Exception as e:
            print("gemini hatasi:", h["kaynak"], e, file=sys.stderr)
            continue
        tweet = (j.get("tweet") or "").strip()
        if j.get("sonuc_var") and float(j.get("guven", 0)) >= 0.7 and 20 < len(tweet) <= 220 \
                and not any(y in tweet.lower() for y in YASAK):
            return tweet, h["kaynak"], gorsel
    return None, None, None


def calistir(saat):
    gorulen = set(json.loads(GORULEN.read_text(encoding="utf-8"))) if GORULEN.exists() else set()
    kayit = json.loads(DENEME.read_text(encoding="utf-8")) if DENEME.exists() else []
    _, konular = haber.calistir(saat)
    yeni = 0
    for c in konular:
        if yeni >= CALISMA_LIMIT:
            break
        if c["kaynak_sayisi"] < int(os.environ.get("HABER_MIN_KAYNAK", "2")):
            continue
        anahtar = "|".join(sorted(haber.kume(c["haberler"][0]["baslik"])))
        if anahtar in gorulen:
            continue
        gorulen.add(anahtar)  # sonuc yoksa da tekrar denemeyiz (kota)
        tweet, kaynak, gorsel = sonuc_cikar(c)
        if not tweet:
            print("elendi (sonuc yok/belirsiz):", c["haberler"][0]["baslik"])
            continue
        kaynaklar = ", ".join(sorted({h["kaynak"] for h in c["haberler"]}))
        taslak = f"{tweet}\n\nKaynak: {kaynaklar}"
        durum = "gonderilmedi-deneme"
        if os.environ.get("HABER_CANLI") == "1":
            bugun = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if sum(1 for k in kayit if k.get("durum") == "paylasildi" and k["zaman"][:10] == bugun) >= GUNLUK_LIMIT:
                durum = "limit-doldu"
            else:
                try:
                    try:
                        buffer_gonder(taslak, gorsel)
                    except Exception as e:
                        if not gorsel:
                            raise
                        print("gorselli gonderim olmadi, metinle denenecek:", e, file=sys.stderr)
                        gorsel = None
                        buffer_gonder(taslak)
                    durum = "paylasildi"
                except Exception as e:
                    print("paylasim hatasi:", e, file=sys.stderr)
                    durum = "hata"
                    hata_metni = str(e)[:300]
                    gorulen.discard(anahtar)  # gonderilemedi: sonraki calismada tekrar denensin
        kayit.append({"zaman": datetime.now(timezone.utc).isoformat(), "tur": c["tur"], "taslak": taslak,
                      "linkler": [h["link"] for h in c["haberler"]], "durum": durum, "gorsel": gorsel,
                      **({"hata": hata_metni} if durum == "hata" else {})})
        print("TASLAK (" + durum + "):\n" + taslak + "\n")
        yeni += 1
    DATA.mkdir(exist_ok=True)
    GORULEN.write_text(json.dumps(sorted(gorulen)[-500:], ensure_ascii=False), encoding="utf-8")
    DENEME.write_text(json.dumps(kayit[-200:], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(konular)} konu, {yeni} yeni taslak")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    calistir(float(sys.argv[sys.argv.index("--saat") + 1]) if "--saat" in sys.argv else 12)
