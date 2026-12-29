"""Build the index of the accompaniments of a hymnal and upload them to its release."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

STEM = r"[A-Za-z0-9_]+"
BATCH = 20
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build_index(code, mp3s, hymns):
    """mp3s maps a file stem to its size. hymns is the set of hymn stems."""
    bad = [n for n in [code, *mp3s] if not re.fullmatch(STEM, n)]
    if bad:
        raise SystemExit("\n".join(f"not a safe name: {n!r}" for n in bad))
    files = [{"name": n, "bytes": mp3s[n]} for n in sorted(mp3s) if n in hymns]
    skipped = sorted(n for n in mp3s if n not in hymns)
    return {"code": code, "files": files}, skipped


def dump_index(index):
    # one file per line keeps the diff of a changed file to one line
    rows = ",\n".join(f'    {{ "name": {json.dumps(f["name"])}, "bytes": {f["bytes"]} }}' for f in index["files"])
    return f'{{\n  "code": {json.dumps(index["code"])},\n  "files": [\n{rows}\n  ]\n}}\n'


def to_upload(index, assets):
    """assets maps an asset name of the release to its size. The index always goes last."""
    names = [f"{f['name']}.mp3" for f in index["files"] if assets.get(f"{f['name']}.mp3") != f["bytes"]]
    return names + ["index.json"]


def batches(names, size=BATCH):
    return [names[i:i + size] for i in range(0, len(names), size)]


def index_cmd(code):
    mp3_dir = os.path.join(REPO, "audio", code)
    hymn_dir = os.path.join(REPO, "hymnals", code)
    if not os.path.isdir(hymn_dir):
        raise SystemExit(f"no hymnal folder {hymn_dir}")
    hymns = {n.removesuffix(".txt") for n in os.listdir(hymn_dir) if n.endswith(".txt")}
    mp3s = {n.removesuffix(".mp3"): os.path.getsize(os.path.join(mp3_dir, n))
            for n in os.listdir(mp3_dir) if n.endswith(".mp3") and not n.startswith(".")}
    index, skipped = build_index(code, mp3s, hymns)
    for n in skipped:
        print(f"skipped {n}.mp3: no hymn")
    with open(os.path.join(REPO, "audio", f"{code}.json"), "w", encoding="utf-8") as f:
        f.write(dump_index(index))
    print(f"indexed {len(index['files'])} files")


def gh(*args):
    return subprocess.run(["gh", *args], cwd=REPO, capture_output=True, text=True)


def release_assets(tag):
    """Gives None when the release does not exist."""
    r = gh("release", "view", tag, "--json", "assets")
    if r.returncode != 0:
        if "not found" in r.stderr.lower():
            return None
        raise SystemExit(r.stderr.strip())
    return {a["name"]: a["size"] for a in json.loads(r.stdout)["assets"]}


def upload_cmd(code, dry_run):
    if not re.fullmatch(STEM, code):
        raise SystemExit(f"not a safe name: {code!r}")
    tag = f"audio-{code}"
    index_path = os.path.join(REPO, "audio", f"{code}.json")
    with open(index_path, encoding="utf-8") as f:
        index = json.load(f)
    assets = release_assets(tag)
    if assets is None:
        print(f"create release {tag}")
        if not dry_run:
            r = gh("release", "create", tag, "--title", tag, "--notes", f"Accompaniments of {code}.",
                   "--latest=false")
            if r.returncode != 0:
                raise SystemExit(r.stderr.strip())
        assets = {}
    names = to_upload(index, assets)
    print(f"{len(index['files']) - len(names) + 1} files are already in the release")
    with tempfile.TemporaryDirectory() as tmp:
        # gh names an asset by its file name
        shutil.copy(index_path, os.path.join(tmp, "index.json"))
        paths = {n: os.path.join(REPO, "audio", code, n) for n in names}
        paths["index.json"] = os.path.join(tmp, "index.json")
        # the index waits until every mp3 it names is up
        for batch in batches(names[:-1]) + [["index.json"]]:
            print(f"upload {' '.join(batch)}")
            if dry_run:
                continue
            r = gh("release", "upload", tag, "--clobber", *(paths[n] for n in batch))
            if r.returncode != 0:
                raise SystemExit(f"{r.stderr.strip()}\nThe batch failed. Run upload again.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index").add_argument("code")
    u = sub.add_parser("upload")
    u.add_argument("code")
    u.add_argument("--dry-run", action="store_true", help="print what it would do and write nothing")
    a = p.parse_args(argv)
    if a.cmd == "index":
        index_cmd(a.code)
    else:
        upload_cmd(a.code, a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
