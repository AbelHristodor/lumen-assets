"""Convert Beblia Bible XML files into the JSON that Lumen loads."""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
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
    odd = {"books_outside_canon": 0, "books_nested": 0}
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


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_URL = "https://github.com/AbelHristodor/lumen-assets/releases/download"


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


def discover(beblia_dir, repo_dir):
    index, languages, index_path = _load(repo_dir)
    files = sorted(n for n in os.listdir(beblia_dir)
                   if n.endswith("Bible.xml") and os.path.isfile(os.path.join(beblia_dir, n)))
    known = {e["source"] for e in index}
    gone = [f"source file is gone: {s}" for s in sorted(known - set(files))]
    new = [n for n in files if n not in known]
    unknown = [f"no row in languages.json: {n}" for n in files if not {"".join(split_name(n)), split_name(n)[0]} & languages.keys()]
    if gone or unknown:
        raise SystemExit("\n".join(gone + unknown))
    for n in new:
        index.append(propose(n, read_header(os.path.join(beblia_dir, n)), languages, index))
    index.sort(key=lambda e: (e["language"], e["code"], e["source"]))
    with open(index_path, "w", encoding="utf-8") as f:
        f.write(_dump(index))
    return len(new)


def build(beblia_dir, out_dir, repo_dir, base_url):
    index, languages, _ = _load(repo_dir)
    problems = check(index, languages)
    if problems:
        raise SystemExit("\n".join(problems))
    public = []
    odd = Counter()
    for i, e in enumerate(index, 1):
        try:
            books, file_odd = convert(os.path.join(beblia_dir, e["source"]))
            os.makedirs(os.path.join(out_dir, e["release"]), exist_ok=True)
            with open(os.path.join(out_dir, e["release"], f"{e['code']}.zip"), "wb") as f:
                f.write(zip_bytes(e["code"], books))
        except Exception:
            print(f"failed: {e['source']}", file=sys.stderr)
            raise
        odd.update(file_odd)
        public.append({k: v for k, v in e.items() if k not in ("source", "release")}
                      | {"url": f"{base_url}/{e['release']}/{e['code']}.zip", "coverage": coverage(books)})
        if i % 50 == 0:
            print(f"{i} of {len(index)} files")
    for k, n in odd.items():
        print(f"{k}: {n}")
    with open(os.path.join(out_dir, "bibles.json"), "w", encoding="utf-8") as f:
        f.write(_dump(public))


def plan_publish(local, remote):
    return (sorted(n for n, d in local.items() if remote.get(n) != d),
            sorted(n for n in remote if n not in local))


def wanted_files(index):
    wanted = {}
    for e in index:
        wanted.setdefault(e["release"], []).append(f"{e['code']}.zip")
    return {r: sorted(names) for r, names in wanted.items()}


def _gh(*args):
    tries = 0
    while True:
        r = subprocess.run(["gh", *args], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout
        if "rate limit" in r.stderr.lower():
            # direct because through _gh a rate limited lookup would recurse, a failed one waits a minute
            lookup = subprocess.run(["gh", "api", "rate_limit", "--jq", ".resources.core.reset"],
                                    capture_output=True, text=True)
            try:
                if lookup.returncode != 0:
                    raise ValueError(lookup.stderr)
                time.sleep(max(0, int(lookup.stdout) - time.time()) + 5)
            except ValueError:
                time.sleep(60)
            continue
        tries += 1
        if tries == 3:
            raise RuntimeError(f"gh {' '.join(args)}: {r.stderr.strip()}")


def _sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def publish(out_dir, repo_dir):
    wanted = wanted_files(_load(repo_dir)[0])
    missing = [os.path.join(out_dir, r, n) for r, names in wanted.items() for n in names
               if not os.path.isfile(os.path.join(out_dir, r, n))]
    if missing:
        raise SystemExit("missing from the build:\n" + "\n".join(missing))
    tags = set(_gh("release", "list", "--limit", "1000", "--json", "tagName", "--jq", ".[].tagName").split())
    for tag in sorted(set(wanted) | {t for t in tags if re.fullmatch(r"bibles-[0-9]+", t)}):
        folder = os.path.join(out_dir, tag)
        if tag not in tags:
            _gh("release", "create", tag, "--title", f"Bibles {tag.removeprefix('bibles-')}",
                "--notes", "Lumen downloads its Bibles from here.")
        rid = _gh("release", "view", tag, "--json", "databaseId", "--jq", ".databaseId").strip()
        remote = {}
        for line in _gh("api", "--paginate", f"repos/{{owner}}/{{repo}}/releases/{rid}/assets",
                        "--jq", '.[] | [.name, .digest // ""] | @tsv').splitlines():
            name, _, digest = line.partition("\t")
            remote[name] = digest.removeprefix("sha256:")
        local = {n: _sha256(os.path.join(folder, n)) for n in wanted.get(tag, [])}
        up, gone = plan_publish(local, remote)
        print(f"{tag}: {len(up)} to upload, {len(gone)} to delete")
        for i in range(0, len(up), 20):
            _gh("release", "upload", tag, *(os.path.join(folder, n) for n in up[i:i + 20]), "--clobber")
        for n in gone:
            _gh("release", "delete-asset", tag, n, "--yes")
    _gh("release", "upload", "catalog", os.path.join(out_dir, "bibles.json"), "--clobber")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("discover").add_argument("beblia")
    sub.add_parser("check")
    b = sub.add_parser("build")
    b.add_argument("beblia")
    b.add_argument("out")
    b.add_argument("--base-url", default=BASE_URL)
    sub.add_parser("publish").add_argument("out")
    a = p.parse_args(argv)
    if a.cmd == "discover":
        print(f"added {discover(a.beblia, REPO)} entries")
    elif a.cmd == "check":
        index, languages, _ = _load(REPO)
        problems = check(index, languages)
        for line in problems:
            print(line)
        if problems:
            sys.exit(1)
    elif a.cmd == "build":
        build(a.beblia, a.out, REPO, a.base_url)
    else:
        publish(a.out, REPO)


if __name__ == "__main__":
    main()
