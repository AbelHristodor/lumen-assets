# Lumen assets

The hymnals that [Lumen](https://github.com/AbelHristodor/lumen) downloads.

## Layout

- `hymnals/index.json` lists the hymnals.
- `hymnals/<code>/` holds one text file per song.

A code uses only letters, digits and `_`. The part before `_` is the language, as in `ro_ic920` or `it_cl`.

## Publishing

Every push to `main` runs the Publish catalog workflow. It checks the catalog with Lumen's own test. Then it replaces the files of the release named `catalog` with `hymnals.json` and one `<code>.zip` per hymnal.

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
