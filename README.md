# Lumen assets

The hymnals and Bibles that [Lumen](https://github.com/AbelHristodor/lumen) downloads.

## Layout

- `hymnals/index.json` lists the hymnals.
- `hymnals/<code>/` holds one text file per song.

A code uses only letters, digits and `_`. The part before `_` is the language, as in `ro_ic920` or `it_cl`.

## Publishing

A push to `main` that changes `hymnals` runs the Publish catalog workflow. It checks the catalog with Lumen's own test. Then it uploads `hymnals.json` and one `<code>.zip` per hymnal to the release named `catalog`. These overwrite the hymnal files of the same name. It leaves every other file of the release alone. So `bibles.json` stays.

Lumen reads from `https://github.com/AbelHristodor/lumen-assets/releases/download/catalog`. It checks that address at every start and downloads a hymnal again when its file changed. There are no versions. The newest push is what every app gets.

## Add or change a hymnal

1. Put the songs in `hymnals/<code>/`, one `.txt` file per song, named by its number such as `001.txt`.
2. Add an entry to `hymnals/index.json` with `code`, `name`, `abbreviation`, `language`, `songs`, `default` and `public_domain`. `songs` is the number of files. At most one hymnal per language is the default.
3. Push to `main`.

A song file looks like this:

```
Title: Plecați-vă lui Dumnezeu!
Number: 1

[Verse 1]
Plecați-vă lui Dumnezeu,
Popoare-oriunde vă găsiți;

[Chorus]
...
```

Every slide has a label. Verses count from 1. A slide holds at most 12 lines.

## Check before you push

With this repo next to a checkout of Lumen:

```
cd ../lumen
cargo test -p sda-core --test hymnal_test
```

Or point `LUMEN_ASSETS` at this folder.

## Bibles

The Bibles come from [Beblia](https://github.com/Beblia/Holy-Bible-XML-Format). It holds 1048 Bible XML files. The copyright of each version belongs to its owner. No Bible text is in this repo.

- `bibles/beblia.pin` holds the Beblia commit every build reads.
- `bibles/index.json` lists one entry per Beblia file.
- `bibles/languages.json` maps a file name to a language and its code.
- `tools/bibles.py` builds and publishes the Bibles.

A code is `<lang>_<version>`, as in `ro_vdc` or `en_kjv`. It matches `^[a-z]{2,3}_[a-z0-9]+$`. `<lang>` is the two letter ISO 639-1 code. A language with no two letter code takes its three letter ISO 639-3 code. It comes from `bibles/languages.json`. A row is keyed by the file name prefix such as `Romanian` or by the file stem such as `Greek1550`. The stem row wins. `<version>` is the short name of the version in lower case letters and digits.

Run the commands from the repo root:

```
python3 tools/bibles.py discover <beblia checkout>
python3 tools/bibles.py check
python3 tools/bibles.py build <beblia checkout> <out dir>
```

`discover` adds an entry for every Beblia file that no entry names. It never changes an entry that exists. It leaves `code` empty when it cannot make one. Fill those by hand. It stops when an entry names a file that is gone. It also stops when a file has no row in `bibles/languages.json`.

`check` checks the index and the codes.

`build` writes one `<code>.zip` per Bible. The zip holds `<code>.json`, an array of the 66 books in canon order. Each book is `{"chapters": [[verse, ...]]}`. A missing book has no chapters. A missing verse is an empty string. It also writes `bibles.json`, the index with a `url` and a `coverage` of `full`, `nt` or `partial` for each Bible.

The unit tests:

```
python3 -m unittest discover -s tools -p 'test_*.py' -v
```

A push to `main` that changes `bibles`, `tools` or the workflow runs the Publish Bibles workflow. It fetches Beblia at the pin, runs the unit tests, checks that the index lists every Beblia file, builds and runs Lumen's own test on the result. Then it publishes. The zips go to the releases `bibles-1`, `bibles-2` and so on, at most 900 in each, because a release holds at most 1000 files. `bibles.json` goes to the release `catalog` next to `hymnals.json`. Only new or changed files are uploaded. Files the index no longer lists are deleted.

### Add a version

A version comes from Beblia. Once its file is at the pinned commit, run `discover` and fill the new codes. Then run `check` and push.

### Move the pin

1. Fetch the new Beblia commit into a checkout.
2. Write its sha to `bibles/beblia.pin`.
3. Run `discover` on that checkout and fill the new codes.
4. Run `check`.
5. Push to `main`.
