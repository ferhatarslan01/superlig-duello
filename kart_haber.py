"""Haber karti (1080x1080 PNG): etiket + baslik + takim + kaynaklar. Haber metni/gorseli kullanilmaz, yalniz baslik ve kaynak adi."""
from PIL import Image, ImageDraw

from duello import HESAP, font, sigdir
from kart_kadro import RENK
from kart_v2 import ARKA, BEYAZ, CIZGI, ETIKET, PANEL, SOLUK
import fotograf

W = H = 1080
ADLAR = {"galatasaray": "Galatasaray", "fenerbahce": "Fenerbahçe", "besiktas": "Beşiktaş", "trabzonspor": "Trabzonspor"}
ETIKETLER = {"resmi-transfer": ("RESMİ", (46, 204, 113)), "sakatlik": ("SAKATLIK", (231, 76, 60)),
             "aciklama": ("AÇIKLAMA", (52, 152, 219)), "transfer-iddiasi": ("TRANSFER İDDİASI", (255, 214, 10)),
             "diger": ("HABER", (52, 152, 219))}


def sar(d, metin, max_w, boyut):
    """Basligi max_w'ye gore satirlara boler; 5 satira siginca boyutu kucultur."""
    while True:
        f = font(boyut)
        satirlar, cur = [], ""
        for k in metin.split():
            t = (cur + " " + k).strip()
            if d.textlength(t, font=f) <= max_w:
                cur = t
            else:
                satirlar.append(cur)
                cur = k
        satirlar.append(cur)
        if len(satirlar) <= 5 or boyut <= 44:
            return f, satirlar
        boyut -= 4


def ciz(c, yol):
    """c: haber.py kume kaydi (tur, takimlar, haberler, kaynak_sayisi)."""
    etiket, renk = ETIKETLER.get(c["tur"], ETIKETLER["diger"])
    takim = c["takimlar"][0] if len(c["takimlar"]) == 1 else None
    ana = RENK.get(fotograf.norm(ADLAR.get(takim, "")), (None, None))[0] if takim else None
    img = Image.new("RGB", (W, H), ARKA)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 12], fill=renk)
    d.text((60, 70), "SÜPER LİG HABER", font=font(30), fill=SOLUK, anchor="lm")
    ew = d.textlength(etiket, font=font(46)) + 56
    d.rounded_rectangle([60, 120, 60 + ew, 196], 18, fill=renk)
    d.text((60 + ew / 2, 158), etiket, font=font(46), fill=(15, 20, 30), anchor="mm")
    if takim:
        ad = ADLAR[takim].upper()
        d.text((W - 60, 158), ad, font=sigdir(d, ad, 420, 46), fill=BEYAZ, anchor="rm")
        if ana:
            d.rectangle([60, 232, W - 60, 238], fill=tuple(max(60, v) for v in ana))
    f, satirlar = sar(d, c["haberler"][0]["baslik"], W - 120, 84)
    y = 300
    for s in satirlar:
        d.text((60, y), s, font=f, fill=BEYAZ)
        y += int(f.size * 1.18)
    kaynaklar = ", ".join(sorted({h["kaynak"] for h in c["haberler"]}))
    d.rounded_rectangle([60, 850, W - 60, 930], 18, fill=PANEL)
    d.text((90, 890), f"Kaynak: {kaynaklar}", font=sigdir(d, kaynaklar, 860, 34, False, 24), fill=ETIKET, anchor="lm")
    d.line([60, 988, W - 60, 988], fill=CIZGI, width=2)
    d.text((60, 1030), HESAP, font=font(42), fill=BEYAZ, anchor="lm")
    d.text((W - 60, 1030), "Kaynakların haberi aktarılmıştır", font=font(24, False), fill=SOLUK, anchor="rm")
    img.save(yol)
    return yol
