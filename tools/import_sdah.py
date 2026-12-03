"""One time import of the Seventh-day Adventist Hymnal as `hymnals/en_sdah`.

The source is the `Database` folder of https://github.com/Kalradia/AdventistHymnal.
It ran once. The text songs are the source now, so do not run it again over
songs that were edited by hand.

    python3 tools/import_sdah.py <path to Database>
"""

import json
import shutil
import sys
from pathlib import Path

CODE = "en_sdah"
ENTRY = {
    "code": CODE,
    "name": "Seventh-day Adventist Hymnal",
    "abbreviation": "SDAH",
    "language": "English",
    "songs": 0,
    "default": True,
    # The source marks 166 of the 695 hymns as copyrighted.
    "public_domain": False,
}
MAX_LINES = 12  # Lumen's hymnal_test allows no taller slide.


def clean(line):
    # A whole line in square brackets would read as a label.
    return " ".join(line.replace("[", "(").replace("]", ")").split())


def play_order(hymn, keys):
    order = hymn["StanzaOrder"]
    if set(order) == set(keys):
        return order
    # 147, 205 and 224 list an order that drops a stanza. Sing every verse
    # and the chorus after each one.
    chorus = [k for k in keys if k.startswith("Chorus")]
    return [x for k in keys if not k.startswith("Chorus") for x in [k, *chorus]]


def convert(hymn):
    stanzas = {}
    for s in hymn["Stanzas"]:
        ref = s["Reference"]
        key = f"{ref['Type']} {ref['Number']}" if ref["Number"] else ref["Type"]
        assert key not in stanzas, (hymn["Number"], key)
        stanzas[key] = [c for c in map(clean, s["Lines"]) if c]
    # The source merged verses 2 and 3 of hymn 409 into one stanza.
    if hymn["Number"] == 409:
        both = stanzas.pop("Verse 2")
        stanzas = {"Verse 1": stanzas["Verse 1"], "Verse 2": both[:4], "Verse 3": both[4:], "Verse 4": stanzas["Verse 4"]}
        hymn = {**hymn, "StanzaOrder": list(stanzas)}

    out = [f"Title: {clean(hymn['Title'])}", f"Number: {hymn['Number']}"]
    verse = 0
    for key in play_order(hymn, list(stanzas)):
        lines = stanzas[key]
        if key.startswith("Verse"):
            verse += 1
            key = f"Verse {verse}"
        slides = -(-len(lines) // MAX_LINES)
        size = -(-len(lines) // slides)
        for i in range(0, len(lines), size):
            out += ["", *([f"[{key}]"] if i == 0 else []), *lines[i : i + size]]
    return "\n".join(out) + "\n"


def main(database):
    hymnals = Path(__file__).resolve().parent.parent / "hymnals"
    folder = hymnals / CODE
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    files = sorted(Path(database).glob("*.json"))
    for file in files:
        hymn = json.loads(file.read_text(encoding="utf-8-sig"))
        (folder / f"{hymn['Number']:03d}.txt").write_text(convert(hymn), encoding="utf-8")
    songs = len(list(folder.glob("*.txt")))
    assert songs == len(files) > 0, "two hymns share a number or the folder is empty"

    index_file = hymnals / "index.json"
    index = [h for h in json.loads(index_file.read_text(encoding="utf-8")) if h["code"] != CODE]
    index.append({**ENTRY, "songs": songs})
    index_file.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {songs} songs to {folder}")


if __name__ == "__main__":
    main(sys.argv[1])
