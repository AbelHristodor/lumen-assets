"""Convert Beblia Bible XML files into the JSON that Lumen loads."""

import io
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter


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


FIXED_CODES = {"RomanianBible.xml": "ro_vdc", "EnglishKJBible.xml": "en_kjv"}
KEYS = ("code", "name", "abbreviation", "language", "public_domain", "copyright", "source", "release")
RELEASE_SIZE = 900


def split_name(filename):
    stem = filename.removesuffix("Bible.xml")
    prefix = re.match(r"(?:[A-Z][a-z]+)+", stem).group(0)
    return prefix, stem[len(prefix):]


def read_header(path):
    with open(path, "rb") as f:
        for _, el in ET.iterparse(f, events=("start",)):
            return dict(el.attrib)


def short_name(link):
    url = urllib.parse.urlsplit(link)
    if url.hostname not in ("www.bible.com", "bible.com"):
        return ""
    # the last part is <BOOK>.<chapter>.<SHORT NAME> and the short name may hold dots
    parts = url.path.rstrip("/").rpartition("/")[2].split(".", 2)
    if len(parts) < 3:
        return ""
    name = parts[2]
    # some links are escaped twice
    while (decoded := urllib.parse.unquote(name)) != name:
        name = decoded
    return name


def license_flag(text):
    low = text.lower()
    if "public domain" in low:
        return True
    if any(w in low for w in ("©", "copyright", "creative commons", "reserved")):
        return False
    return None


def _slug(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def propose(filename, attrs, languages, index):
    prefix, qualifier = split_name(filename)
    row = languages[prefix]
    short = short_name(attrs.get("link", ""))
    word = row.get("version", "") + qualifier
    codes = {e["code"] for e in index}
    version = _slug(short) or _slug(word)
    code = ""
    if version:
        for c in (f"{row['code']}_{version}", f"{row['code']}_{version}{_slug(qualifier)}"):
            if c not in codes:
                code = c
                break
    names = [attrs[k] for k in ("bible", "title", "name", "language", "translation") if k in attrs]
    parts = [attrs[k] for k in ("status", "Copyright", "copyright", "version", "info") if k in attrs]
    if "bible" in attrs and "translation" in attrs:
        parts.append(attrs["translation"])
    copyright = " ".join(parts)
    counts = Counter(e["release"] for e in index)
    n = 1
    while counts[f"bibles-{n}"] >= RELEASE_SIZE:
        n += 1
    return {
        "code": FIXED_CODES.get(filename, code),
        "name": names[0].strip().removesuffix(" - No Year") if names else "",
        "abbreviation": short or word,
        "language": row["language"],
        "public_domain": license_flag(copyright),
        "copyright": copyright,
        "source": filename,
        "release": f"bibles-{n}",
    }


def check(index, languages):
    problems = []
    lang_codes = {row["code"] for row in languages.values()}
    for e in index:
        for k in KEYS:
            if k not in e or (e[k] in ("", None) and k not in ("copyright", "public_domain")):
                problems.append(f"{e.get('source')}: {k} is missing or empty")
            elif k == "public_domain" and not any(e[k] is v for v in (True, False, None)):
                problems.append(f"{e.get('source')}: public_domain {e[k]!r} is not true, false or null")
        code = e.get("code", "")
        if code and not re.fullmatch(r"[a-z]{2,3}_[a-z0-9]+", code):
            problems.append(f"{e.get('source')}: bad code {code!r}")
        elif code and code.partition("_")[0] not in lang_codes:
            problems.append(f"{e.get('source')}: language of {code!r} is not in languages")
    for k in ("code", "source"):
        for value, n in Counter(e.get(k) for e in index if e.get(k)).items():
            if n > 1:
                problems.append(f"{k} {value!r} repeats")
    for release, n in Counter(e.get("release") for e in index).items():
        if n > RELEASE_SIZE:
            problems.append(f"release {release} has {n} entries, more than {RELEASE_SIZE}")
    order = [(e.get("language", ""), e.get("code", "")) for e in index]
    if order != sorted(order):
        problems.append("index is not sorted by language and code")
    return problems
