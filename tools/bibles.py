"""Convert Beblia Bible XML files into the JSON that Lumen loads."""

import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile


class ConvertError(Exception):
    pass


def _number(el, seen, path, low=1):
    raw = el.get("number") or ""
    if not re.fullmatch(r"[0-9]+", raw) or int(raw) < low:
        raise ConvertError(f"{path}: bad {el.tag} number {raw!r}")
    n = int(raw)
    if n in seen:
        raise ConvertError(f"{path}: {el.tag} number {n} repeats")
    seen.add(n)
    return n


def _put(items, n, value, blank):
    items.extend(blank() for _ in range(n - len(items)))
    items[n - 1] = value


def convert(path):
    books = [[] for _ in range(66)]
    odd = {"books_outside_canon": 0}
    seen_books = set()
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise ConvertError(f"{path}: {e}") from e
    for book in root.iter("book"):
        b = _number(book, seen_books, path, low=0)
        chapters = []
        seen_chapters = set()
        for chapter in book.iter("chapter"):
            c = _number(chapter, seen_chapters, path)
            verses = []
            seen_verses = set()
            for verse in chapter.iter("verse"):
                v = _number(verse, seen_verses, path)
                _put(verses, v, " ".join("".join(verse.itertext()).split()), str)
            _put(chapters, c, verses, list)
        if not 1 <= b <= 66:
            odd["books_outside_canon"] += 1
        else:
            books[b - 1] = chapters
    if not any(v for book in books for ch in book for v in ch):
        raise ConvertError(f"{path}: no verse text")
    return books, odd


def coverage(books):
    has = {n for n, book in enumerate(books, 1) if any(v for ch in book for v in ch)}
    if len(has) == 66:
        return "full"
    if has == set(range(40, 67)):
        return "nt"
    return "partial"


def zip_bytes(code, books):
    data = json.dumps([{"chapters": b} for b in books], ensure_ascii=False, separators=(",", ":"))
    info = zipfile.ZipInfo(f"{code}.json", date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(info, data.encode(), compresslevel=9)
    return buf.getvalue()
