"""Core per Card Sheet Builder: parsing liste, Scryfall, immagini e PDF.

Pensato per girare sia da CLI sia dentro Streamlit Community Cloud.
Non usa `sips`: la nitidezza e' calcolata con Pillow.
"""
import argparse
import hashlib
import io
import json
import os
import random
import re
import struct
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import requests
from PIL import Image, ImageFilter, ImageStat

BASIC_LANDS = {"forest", "mountain", "plains", "island", "swamp", "wastes"}
SCRYFALL_FILTER = " -is:promo -set:sld -st:masterpiece -st:memorabilia -is:borderless -is:showcase -is:extendedart -is:etched"
HEADERS = {"User-Agent": "CardSheetBuilder/1.0", "Accept": "application/json"}


def is_basic(name: str) -> bool:
    return name.lower().replace("snow-covered ", "") in BASIC_LANDS


ListEntry = Tuple[int, str, str, str]


def parse_list(text: str) -> Tuple[List[ListEntry], List[dict]]:
    """Ritorna (entries, errors). Ogni entry e' (quantita, nome, set, numero)."""
    entries: List[ListEntry] = []
    errors: List[dict] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = re.match(r"(\d+)x?\s+(.+?)\s+\((\w+)\)\s+(\S+)", line)
        if m:
            qty, name, st, num = int(m.group(1)), m.group(2), m.group(3).lower(), m.group(4)
        else:
            m = re.match(r"(\d+)x?\s+(.+?)\s*$", line)
            if not m:
                if not re.match(r"\d", line):
                    errors.append({"line": raw_line.strip(), "reason": "manca il numero davanti alla carta"})
                else:
                    errors.append({"line": raw_line.strip(), "reason": "formato non valido: usa '1 Nome Carta' o '1 Nome (SET) 123'"})
                continue
            qty, name, st, num = int(m.group(1)), m.group(2), "", ""
        entries.append((qty, name, st, num))
    return entries, errors


class Scryfall:
    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.cache_dir / "meta.json"
        self.meta: Dict[str, dict] = {}
        if self.meta_path.exists():
            try:
                self.meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
            except Exception:
                self.meta = {}
        self.session = requests.Session()
        self.session.headers.update(HEADERS)

    def _save_meta(self) -> None:
        self.meta_path.write_text(json.dumps(self.meta, ensure_ascii=False), encoding="utf-8")

    def get_json(self, url: str) -> Optional[dict]:
        for attempt in range(8):
            try:
                time.sleep(0.15)
                r = self.session.get(url, timeout=30)
                if r.status_code == 404:
                    return None
                r.raise_for_status()
                return r.json()
            except requests.HTTPError:
                time.sleep(0.5 + attempt)
            except Exception:
                time.sleep(0.5 + attempt)
        return None

    def search(self, q: str) -> List[dict]:
        url = "https://api.scryfall.com/cards/search?q=" + requests.utils.quote(q) + "&unique=prints&order=released&dir=desc"
        r = self.get_json(url)
        return (r or {}).get("data", [])

    def card_by_set_num(self, st: str, num: str) -> Optional[dict]:
        return self.get_json(f"https://api.scryfall.com/cards/{st}/{requests.utils.quote(num)}")

    def download(self, url: str) -> Path:
        digest = hashlib.md5(url.split("?")[0].encode("utf-8")).hexdigest()
        path = self.cache_dir / f"{digest}.jpg"
        if path.exists() and path.stat().st_size > 0:
            return path
        for attempt in range(8):
            try:
                time.sleep(0.15)
                r = self.session.get(url, timeout=60)
                if r.status_code == 404:
                    raise RuntimeError(f"404 immagine: {url}")
                r.raise_for_status()
                if not r.content:
                    raise RuntimeError(f"immagine vuota: {url}")
                path.write_bytes(r.content)
                return path
            except Exception:
                if attempt == 7:
                    raise
                time.sleep(0.5 + attempt)
        raise RuntimeError(f"download fallito: {url}")


def faces(card: dict) -> List[str]:
    if card.get("image_uris"):
        return [card["image_uris"]["large"]]
    out = []
    for face in card.get("card_faces", []):
        if face.get("image_uris"):
            out.append(face["image_uris"]["large"])
    return out


def sharpness(path: Path) -> float:
    """Varianza di Laplaciano su una fascia alta dell'immagine: piu' e' alta, piu' e' nitida."""
    with Image.open(path) as im:
        gray = im.convert("L")
        w, h = gray.size
        left, right = int(w * 0.05), int(w * 0.95)
        top, bottom = int(h * 0.10), int(h * 0.40)
        crop = gray.crop((left, top, right, bottom))
        kernel = ImageFilter.Kernel((3, 3), [-1, -1, -1, -1, 8, -1, -1, -1, -1], scale=1, offset=0)
        filtered = crop.filter(kernel)
        return float(ImageStat.Stat(filtered).stddev[0])


def slim(card: Optional[dict]) -> Optional[dict]:
    if not card:
        return None
    return {
        "set": card.get("set"),
        "num": card.get("collector_number"),
        "status": card.get("image_status"),
        "faces": faces(card),
        "layout": card.get("layout"),
    }


def resolve_card(
    name: str,
    st: str,
    num: str,
    scry: Scryfall,
    english_only: bool,
    raw: bool,
    lang: str = "it",
    basic_edition: str = "latest",
) -> Tuple[Optional[dict], Optional[dict]]:
    basic = is_basic(name)
    en_only = english_only or basic
    key = f"{name}|{st}|{num}|{lang}" + ("|en" if en_only else "")
    if key not in scry.meta:
        def srch(q: str) -> List[dict]:
            if not st:
                return scry.search(q + SCRYFALL_FILTER) or scry.search(q)
            return scry.search(q)

        pref = None
        if not raw and not en_only:
            data = srch(f'!"{name}" lang:{lang}')
            candidates = [c for c in data if c.get("image_status") in ("highres_scan", "lowres") and faces(c)]
            candidates.sort(
                key=lambda c: (
                    c.get("set") == st and c.get("collector_number") == num,
                    c.get("image_status") == "highres_scan",
                    c.get("set") == st,
                    c.get("released_at", ""),
                ),
                reverse=True,
            )
            pref = candidates[0] if candidates else None

        en = None
        if basic and not st:
            if basic_edition == "random":
                data = srch(f'!"{name}" lang:en game:paper')
                candidates = [c for c in data if faces(c)]
                en = random.choice(candidates) if candidates else None
            elif basic_edition and basic_edition not in ("latest", "random"):
                data = srch(f'!"{name}" lang:en set:{basic_edition} game:paper')
                en = data[0] if data else None
        if not (pref and pref.get("image_status") == "highres_scan"):
            if not en and st and num:
                en = scry.card_by_set_num(st, num)
            if not en or en.get("lang") != "en" or en.get("image_status") != "highres_scan":
                data = srch(f'!"{name}" lang:en is:hires game:paper') or ([en] if en and en.get("lang") == "en" else []) or scry.search(f'!"{name}" lang:en')
                en = data[0] if data else en
        scry.meta[key] = {"pref": slim(pref), "en": slim(en)}
        scry._save_meta()
    return scry.meta[key]["pref"], scry.meta[key]["en"]


def choose_version(name: str, pref: Optional[dict], en: Optional[dict], scry: Scryfall, meta_key: str, lang: str = "it") -> Tuple[str, str, dict]:
    m = scry.meta[meta_key]
    label = lang.upper()
    if pref and pref["status"] == "highres_scan":
        return lang, f"{label} HD", pref
    if pref and en:
        if "ratio" not in m:
            pref_path = scry.download(pref["faces"][0])
            en_path = scry.download(en["faces"][0])
            m["ratio"] = sharpness(pref_path) / max(sharpness(en_path), 0.01)
            scry._save_meta()
        if m["ratio"] >= 0.8:
            return lang, f"{label} fascia A", pref
        return "en", "EN HD" if en["status"] == "highres_scan" else "EN non HD", en
    if pref:
        return lang, f"{label} non HD", pref
    if en:
        return "en", "EN" + (" HD" if en["status"] == "highres_scan" else " non HD"), en
    raise RuntimeError(f"Carta non trovata: {name}")


def jpg_info(data: bytes) -> Tuple[int, int, int]:
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return w, h, data[i + 9]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        i += 2 + struct.unpack(">H", data[i + 2 : i + 4])[0]
    raise ValueError("JPEG non valido")


def build_pdf(out: List[dict], title: str, gap_mm: float = 0.0) -> bytes:
    imgs = [o["imgs"][0] for o in out if not is_basic(o["name"])]
    backs = [o["imgs"][1] for o in out if len(o["imgs"]) > 1]
    basics = [o["imgs"][0] for o in out if is_basic(o["name"])]
    imgs = imgs + backs + basics

    mm = 72 / 25.4
    pw, ph = 595.276, 841.89
    cw, ch = 63 * mm, 88 * mm
    gap = max(0.0, float(gap_mm)) * mm
    pitch_w, pitch_h = cw + gap, ch + gap
    total_w, total_h = 3 * cw + 2 * gap, 3 * ch + 2 * gap
    if total_w > pw - 10 * mm or total_h > ph - 10 * mm:
        raise ValueError("Gap troppo grande per A4 3x3: riduci il valore in mm.")
    x0 = (pw - total_w) / 2
    yt = max(ph - 16.5 * mm, total_h + 5 * mm)
    objs: List[bytes] = []

    def add(b: bytes) -> int:
        objs.append(b)
        return len(objs)

    catalog = add(b"")
    pages = add(b"")
    kids: List[int] = []
    xo: Dict[str, int] = {}
    for start in range(0, len(imgs), 9):
        page_imgs = imgs[start : start + 9]
        res = []
        stream: List[str] = []
        occ = set()
        for i, path in enumerate(page_imgs):
            r, c = divmod(i, 3)
            occ.add((r, c))
            if path not in xo:
                b = Path(path).read_bytes()
                w, h, nc = jpg_info(b)
                cs = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}[nc]
                xo[path] = add(
                    b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n" % (w, h, cs.encode(), len(b))
                    + b
                    + b"\nendstream"
                )
            res.append((i, xo[path]))
            stream.append("q %.3f 0 0 %.3f %.3f %.3f cm /I%d Do Q" % (cw, ch, x0 + c * pitch_w, yt - r * pitch_h - ch, i))
        # crocette nere con punto bianco ai incroci occupati
        def circle(x: float, y: float, r: float, color: str) -> str:
            k = 0.5523 * r
            segments = [
                ((x - r, y + k), (x, y + r - k), (x, y + r)),
                ((x + k, y + r), (x + r, y + r - k), (x + r, y)),
                ((x + r, y - k), (x + k, y - r), (x, y - r)),
                ((x - k, y - r), (x - r, y - k), (x - r, y)),
            ]
            values: List[float] = [x - r, y]
            for c1, c2, end in segments:
                values.extend([c1[0], c1[1], c2[0], c2[1], end[0], end[1]])
            fmt = "%s g %.3f %.3f m " + "%.3f %.3f %.3f %.3f %.3f %.3f c " * 4 + "f"
            return fmt % tuple([color] + values)

        R = 3.6 * mm
        stream.append("q %.3f %.3f %.3f %.3f re W n" % (x0, yt - total_h, total_w, total_h))
        pts = [(gr, gc) for gr in range(4) for gc in range(4) if any((gr + a, gc + b) in occ for a in (-1, 0) for b in (-1, 0))]
        for gr, gc in pts:
            x, y = x0 + gc * pitch_w, yt - gr * pitch_h
            stream.append(circle(x, y, R, "0"))
        stream.append("Q")
        r0 = 0.3 * mm
        for gr, gc in pts:
            x, y = x0 + gc * pitch_w, yt - gr * pitch_h
            stream.append(circle(x, y, r0, "1"))
        stream.append("0 G 0.3 w")
        a, b = 2 * mm, 7 * mm
        for g in range(4):
            x, y = x0 + g * pitch_w, yt - g * pitch_h
            stream.append("%.3f %.3f m %.3f %.3f l S %.3f %.3f m %.3f %.3f l S" % (x, yt + a, x, yt + b, x, yt - total_h - a, x, yt - total_h - b))
            stream.append("%.3f %.3f m %.3f %.3f l S %.3f %.3f m %.3f %.3f l S" % (x0 - a, y, x0 - b, y, x0 + total_w + a, y, x0 + total_w + b, y))
        content = ("\n".join(stream)).encode("latin1")
        cid = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        xr = " ".join("/I%d %d 0 R" % (i, o) for i, o in res)
        kids.append(
            add(
                (
                    "<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.3f %.3f] /Resources << /XObject << %s >> >> /Contents %d 0 R >>"
                    % (pages, pw, ph, xr, cid)
                ).encode("latin1")
            )
        )
    objs[catalog - 1] = ("<< /Type /Catalog /Pages %d 0 R >>" % pages).encode("latin1")
    objs[pages - 1] = ("<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), " ".join("%d 0 R" % k for k in kids))).encode("latin1")

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objs):
        offsets.append(buf.tell())
        buf.write(b"%d 0 obj\n" % (i + 1) + obj + b"\nendobj\n")
    xref = buf.tell()
    buf.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        buf.write(b"%010d 00000 n \n" % off)
    buf.write(b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref))
    return buf.getvalue()


def process_list(
    text: str,
    workdir: Path,
    title: str,
    include_basics: bool = False,
    english_only: bool = False,
    raw: bool = False,
    lang: str = "it",
    basic_edition: str = "latest",
    gap_mm: float = 0.0,
    progress: Optional[Callable[[int, int, str], None]] = None,
) -> dict:
    entries, parse_errors = parse_list(text)
    errors = list(parse_errors)
    uniq: List[Tuple[str, str, str]] = []
    seen = set()
    for qty, name, st, num in entries:
        if is_basic(name) and not include_basics:
            continue
        if not raw and name in seen:
            continue
        seen.add(name)
        uniq.extend([(name, st, num)] * qty)

    workdir.mkdir(parents=True, exist_ok=True)
    scry = Scryfall(workdir / "cache")
    out: List[dict] = []
    missing: List[str] = []
    total = max(len(uniq), 1)
    for idx, (name, st, num) in enumerate(uniq, 1):
        if progress:
            progress(idx, total, name)
        try:
            pref, en = resolve_card(name, st, num, scry, english_only, raw, lang, basic_edition)
            meta_key = f"{name}|{st}|{num}|{lang}" + ("|en" if english_only or is_basic(name) else "")
            chosen_lang, why, chosen = choose_version(name, pref, en, scry, meta_key, lang)
            imgs = [str(scry.download(u)) for u in chosen["faces"]]
        except Exception as exc:
            reason = str(exc) or "errore sconosciuto"
            if "non trovata" in reason.lower():
                reason = "non trovata su Scryfall"
            errors.append({"line": name, "reason": reason})
            missing.append(name)
            continue
        out.append(
            {
                "name": name,
                "want": f"{st}/{num}",
                "lang": chosen_lang,
                "why": why,
                "got": f"{chosen['set']}/{chosen['num']}",
                "imgs": imgs,
            }
        )
    pdf_bytes = build_pdf(out, title, gap_mm)
    safe_title = re.sub(r"[/:\\]", "-", title or (uniq[0][0] if uniq else "lista"))
    total_images = sum(len(o["imgs"]) for o in out)
    stats = {
        "cards": len(out),
        "backs": sum(1 for o in out if len(o["imgs"]) > 1),
        "pages": (total_images + 8) // 9,
        "missing": missing,
        "errors": errors,
        "skipped_lines": [e["line"] for e in parse_errors],
        "whys": {},
    }
    for o in out:
        stats["whys"][o["why"]] = stats["whys"].get(o["why"], 0) + 1
    return {"pdf": pdf_bytes, "filename": safe_title + ".pdf", "stats": stats}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("list")
    ap.add_argument("outdir")
    ap.add_argument("--cache", default="cache")
    ap.add_argument("--title", default="")
    ap.add_argument("--keepb", action="store_true")
    ap.add_argument("--en", action="store_true")
    ap.add_argument("--raw", action="store_true")
    ap.add_argument("--lang", default="it")
    ap.add_argument("--basic-edition", default="latest")
    ap.add_argument("--gap", type=float, default=0.0)
    args = ap.parse_args()
    text = Path(args.list).read_text(encoding="utf-8")
    result = process_list(
        text,
        Path(args.cache),
        args.title or Path(args.list).stem,
        args.keepb,
        args.en,
        args.raw,
        lang=args.lang,
        basic_edition=args.basic_edition,
        gap_mm=args.gap,
    )
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / result["filename"]).write_bytes(result["pdf"])
    print(outdir / result["filename"])
    print(result["stats"])


if __name__ == "__main__":
    main()
