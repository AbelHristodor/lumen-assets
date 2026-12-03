"""Convert Bible XML files in the Beblia format into the zips that Lumen loads."""

import argparse
import io
import json
import os
import re
import sys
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


def _children(el, tag, path):
    found = el.findall(tag)
    if len(found) != len(list(el.iter(tag))):
        raise ConvertError(f"{path}: a {tag} is not a direct child of its {el.tag}")
    return found


def convert(path):
    books = [[] for _ in range(66)]
    odd = {"books_outside_canon": 0, "verses_outside_canon": 0, "books_nested": 0}
    seen_books = set()
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise ConvertError(f"{path}: {e}") from e
    for book in root.iter("book"):
        if book.find("book") is not None:
            # a book that only wraps books, its inner books come next in iter
            if book.find("chapter") is not None:
                raise ConvertError(f"{path}: book {book.get('number')!r} holds books and chapters")
            odd["books_nested"] += 1
            continue
        b = _number(book, seen_books, path, low=0)
        chapters = []
        seen_chapters = set()
        for chapter in _children(book, "chapter", path):
            c = _number(chapter, seen_chapters, path)
            verses = []
            seen_verses = set()
            for verse in _children(chapter, "verse", path):
                v = _number(verse, seen_verses, path)
                _put(verses, v, " ".join("".join(verse.itertext()).split()), str)
            _put(chapters, c, verses, list)
        if not 1 <= b <= 66:
            odd["books_outside_canon"] += 1
            odd["verses_outside_canon"] += sum(1 for ch in chapters for v in ch if v)
        else:
            books[b - 1] = chapters
    placed = sum(1 for book in books for ch in book for v in ch if v)
    if not placed:
        raise ConvertError(f"{path}: no verse text")
    # a verse in a place the reader does not look would be lost in silence
    found = sum(1 for v in root.iter("verse") if "".join(v.itertext()).split())
    if found != placed + odd["verses_outside_canon"]:
        raise ConvertError(f"{path}: {found} verses hold text but {placed + odd['verses_outside_canon']} were read")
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
KEYS = ("code", "name", "abbreviation", "language", "public_domain", "copyright", "coverage", "source")
COVERAGE = ("full", "nt", "partial")
CODE = r"[a-z]{2,3}_[a-z0-9]+"


def split_name(filename):
    stem = filename.removesuffix("Bible.xml")
    prefix = re.match(r"(?:[A-Z][a-z]+)*", stem).group(0)
    if not prefix:
        raise ValueError(f"{filename}: the name does not start with a word such as Romanian")
    return prefix, stem[len(prefix):]


def read_header(path):
    with open(path, "rb") as f:
        try:
            for _, el in ET.iterparse(f, events=("start",)):
                return dict(el.attrib)
        except ET.ParseError as e:
            raise ConvertError(f"{path}: {e}") from e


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
    row = languages.get(prefix + qualifier) or languages[prefix]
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
    return {
        "code": FIXED_CODES.get(filename, code),
        "name": names[0].strip().removesuffix(" - No Year") if names else "",
        "abbreviation": short or word,
        "language": row["language"],
        "public_domain": license_flag(copyright),
        "copyright": copyright,
        "source": filename,
    }


def check(index, languages, zips):
    problems = []
    lang_codes = {row["code"] for row in languages.values()}
    for e in index:
        for k in KEYS:
            if k not in e or (e[k] in ("", None) and k not in ("copyright", "public_domain")):
                problems.append(f"{e.get('source')}: {k} is missing or empty")
            elif k == "public_domain" and not any(e[k] is v for v in (True, False, None)):
                problems.append(f"{e.get('source')}: public_domain {e[k]!r} is not true, false or null")
            elif k == "coverage" and e[k] not in COVERAGE:
                problems.append(f"{e.get('source')}: coverage {e[k]!r} is not full, nt or partial")
        code = e.get("code", "")
        if code and f"{code}.zip" not in zips:
            problems.append(f"{e.get('source')}: bibles/{code}.zip is missing")
        if code and not re.fullmatch(CODE, code):
            problems.append(f"{e.get('source')}: bad code {code!r}")
        elif code and code.partition("_")[0] not in lang_codes:
            problems.append(f"{e.get('source')}: language of {code!r} is not in languages")
    for k in ("code", "source"):
        for value, n in Counter(e.get(k) for e in index if e.get(k)).items():
            if n > 1:
                problems.append(f"{k} {value!r} repeats")
    for name in sorted(zips - {f"{e.get('code')}.zip" for e in index}):
        problems.append(f"bibles/{name} has no entry")
    order = [(e.get("language", ""), e.get("code", "")) for e in index]
    if order != sorted(order):
        problems.append("index is not sorted by language and code")
    return problems


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(repo_dir):
    index_path = os.path.join(repo_dir, "bibles", "index.json")
    index = []
    if os.path.exists(index_path):
        with open(index_path, encoding="utf-8") as f:
            index = json.load(f)
    with open(os.path.join(repo_dir, "bibles", "languages.json"), encoding="utf-8") as f:
        return index, json.load(f), index_path


def _dump(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _write_index(index, index_path):
    index.sort(key=lambda e: (e["language"], e["code"], e["source"]))
    with open(index_path, "w", encoding="utf-8") as f:
        f.write(_dump(index))


def discover(xml_dir, repo_dir):
    index, languages, index_path = _load(repo_dir)
    files = sorted(n for n in os.listdir(xml_dir)
                   if n.endswith("Bible.xml") and os.path.isfile(os.path.join(xml_dir, n)))
    known = {e["source"] for e in index}
    new = [n for n in files if n not in known]
    problems = []
    for n in files:
        try:
            prefix, qualifier = split_name(n)
        except ValueError as e:
            problems.append(str(e))
            continue
        if not {prefix + qualifier, prefix} & languages.keys():
            problems.append(f"no row in languages.json: {n}")
    headers = {}
    for n in new:
        try:
            headers[n] = read_header(os.path.join(xml_dir, n))
        except ConvertError as e:
            problems.append(str(e))
    if problems:
        raise SystemExit("\n".join(problems))
    for n in new:
        index.append(propose(n, headers[n], languages, index))
    _write_index(index, index_path)
    return len(new)


def build(xml_dir, repo_dir, all=False):
    index, _, index_path = _load(repo_dir)
    bibles = os.path.join(repo_dir, "bibles")
    # a zip without coverage was cut off by a failed build
    todo = [e for e in index if all or "coverage" not in e
            or not os.path.exists(os.path.join(bibles, f"{e['code']}.zip"))]
    problems = [f"{e['source']}: bad code {e['code']!r}" for e in todo if not re.fullmatch(CODE, e["code"])]
    used = Counter(e["code"] for e in index)
    problems += [f"{e['source']}: code {e['code']!r} is used by more than one entry" for e in todo
                 if e["code"] and used[e["code"]] > 1]
    problems += [f"{e['source']}: source file is missing" for e in todo
                 if not os.path.isfile(os.path.join(xml_dir, e["source"]))]
    if problems:
        raise SystemExit("\n".join(problems))
    odd = Counter()
    for i, e in enumerate(todo, 1):
        try:
            books, file_odd = convert(os.path.join(xml_dir, e["source"]))
            with open(os.path.join(bibles, f"{e['code']}.zip"), "wb") as f:
                f.write(zip_bytes(e["code"], books))
        except Exception:
            print(f"failed: {e['source']}", file=sys.stderr)
            raise
        odd.update(file_odd)
        e["coverage"] = coverage(books)
        e["source"] = e.pop("source")  # source stays the last key
        if i % 50 == 0:
            print(f"{i} of {len(todo)} files")
    for k, n in odd.items():
        print(f"{k}: {n}")
    _write_index(index, index_path)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("discover").add_argument("xml_dir")
    sub.add_parser("check")
    b = sub.add_parser("build")
    b.add_argument("xml_dir")
    b.add_argument("--all", action="store_true", help="convert every entry again")
    a = p.parse_args(argv)
    if a.cmd == "discover":
        print(f"added {discover(a.xml_dir, REPO)} entries")
    elif a.cmd == "check":
        index, languages, _ = _load(REPO)
        zips = {n for n in os.listdir(os.path.join(REPO, "bibles")) if n.endswith(".zip")}
        problems = check(index, languages, zips)
        for line in problems:
            print(line)
        if problems:
            sys.exit(1)
    else:
        build(a.xml_dir, REPO, a.all)


if __name__ == "__main__":
    main()
