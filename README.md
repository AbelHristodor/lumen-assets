# Lumen assets

The hymnals and Bibles that [Lumen](https://github.com/AbelHristodor/lumen) downloads.

## Layout

- `hymnals/index.json` lists the hymnals.
- `hymnals/<code>/` holds one text file per song.

A code uses only letters, digits and `_`. The part before `_` is the language, as in `ro_ic920` or `it_cl`.

## Publishing

Only a push to `main` that changes `hymnals` runs the Publish catalog workflow. It can also be run by hand. It checks the catalog with Lumen's own test. Then it uploads `hymnals.json` and one `<code>.zip` per hymnal to the release named `catalog`. These overwrite the hymnal files of the same name. It leaves every other file of the release alone.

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

## Accompaniments

An accompaniment is the recording of one hymn that the congregation sings over. The mp3 files of a hymnal are the files of the release `audio-<code>`. Each hymn has one file. They are never committed. Git ignores the folders under `audio`.

- `audio/<code>/` holds the mp3 files on the machine that uploads them. A file is named by the stem of its hymn file. Examples are `001.mp3` and `664a.mp3`.
- `audio/<code>.json` is the index. It is in git.
- The entry of the hymnal in `hymnals/index.json` has `accompaniments`. It is the number of files in the index.

The index looks like this. Its files are sorted by name.

```json
{
  "code": "ro_ic920",
  "files": [
    { "name": "001", "bytes": 3525632 }
  ]
}
```

`name` is the stem of the hymn file and `bytes` is the size of the mp3.

Run the commands from the repo root:

```
python3 tools/accompaniments.py index <code>
python3 tools/accompaniments.py upload <code> --dry-run
python3 tools/accompaniments.py upload <code>
```

`index` writes `audio/<code>.json` from the mp3 files in `audio/<code>/`. It lists only a file whose hymn is in `hymnals/<code>/` and prints each file it skips. It fails on a name that is not letters, digits and `_`.

`upload` makes the release `audio-<code>` when it is missing. It uploads every file of the index that the release lacks or holds with another size. Then it uploads the index as `index.json`. A failed upload can be run again and it goes on from where it stopped. `--dry-run` prints what it would do and changes nothing.

### Add the accompaniments of a hymnal

1. Put the mp3 files in `audio/<code>/`.
2. Run `index`. Then set `accompaniments` in `hymnals/index.json` to the number of files it indexed.
3. Run Lumen's check:

   ```
   cd ../lumen
   cargo test -p sda-core --test accompaniment_catalog_test
   ```

4. Run `upload` with `--dry-run`. Then run it without.
5. Push the index and the count to `main`.

Keep a backup of the mp3 files. The release has no history.

## Bibles

The Bibles were converted once from [Beblia](https://github.com/Beblia/Holy-Bible-XML-Format). The copyright of each version belongs to its owner.

- `bibles/index.json` lists the Bibles.
- `bibles/<code>.zip` is one Bible.
- `bibles/languages.json` maps a file name to a language and its code.
- `tools/bibles.py` converts a Bible and checks the library.

Lumen reads from `https://raw.githubusercontent.com/AbelHristodor/lumen-assets/main/bibles`. It downloads `index.json` and then `<code>.zip` for each Bible the user picks. A push to `main` is the publish. There is no release and no publish step for Bibles.

A code is `<lang>_<version>`, as in `ro_vdc` or `en_kjv`. It matches `^[a-z]{2,3}_[a-z0-9]+$`. `<lang>` is the two letter ISO 639-1 code. A language with no two letter code takes its three letter ISO 639-3 code. It comes from `bibles/languages.json`. A row is keyed by the file name prefix such as `Romanian` or by the file stem such as `Greek1550`. The stem row wins. `<version>` is the short name of the version in lower case letters and digits.

An entry of the index has `code`, `name`, `abbreviation`, `language`, `public_domain`, `copyright`, `coverage` and `source`. `coverage` is `full`, `nt` or `partial`. `source` is the name of the XML file the Bible was made from.

A zip holds `<code>.json`, an array of the 66 books in canon order. Each book is `{"chapters": [[verse, ...]]}`. A missing book has no verse with text. A missing verse is an empty string.

Run the commands from the repo root:

```
python3 tools/bibles.py discover <xml dir>
python3 tools/bibles.py check
python3 tools/bibles.py build <xml dir>
```

`discover` adds an entry for every `*Bible.xml` file in the folder that no entry names. It never changes an entry that exists. It leaves `code` empty when it cannot make one. It stops when a file has no row in `bibles/languages.json`. It also stops when it cannot read the name or the header of a file.

`check` reads only the repo. It checks the index and the codes. It fails when an entry has no zip or a zip has no entry.

`build` converts every entry that has no zip or no `coverage`. A failed build can leave a zip with no `coverage`. The next build converts it again. It writes the zip into `bibles` and sets `coverage` in the index. It leaves every other entry alone. `--all` converts every entry again. It stops before it writes anything when a code is empty, a code is used by more than one entry or a source file is missing.

The unit tests:

```
python3 -m unittest discover -s tools -p 'test_*.py' -v
```

A pull request or a push to `main` that changes `bibles`, `tools` or the workflow runs the Check Bibles workflow. It runs the unit tests and `check`. Then it runs Lumen's own test, which loads every zip. It publishes nothing.

### Add a Bible

1. Put its XML file in the Beblia format in any folder.
2. Run `discover` on that folder. When it stops on a file with no row, add a row for its prefix to `bibles/languages.json` and run it again.
3. Fill the new `code` and `abbreviation` by hand if they are empty.
4. Run `build` on that folder and then `check`.
5. Open a pull request. Merge it only when Check Bibles passes. A push to `main` is the publish. The local `check` does not load a zip, but Check Bibles does.

To change a Bible that is already listed, delete its zip. Then run `build` with a folder that holds its XML file.
