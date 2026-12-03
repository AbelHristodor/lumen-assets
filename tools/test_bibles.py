import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock

from bibles import (ConvertError, _gh, build, check, convert, coverage, discover, license_flag,
                    plan_publish, propose, read_header, short_name, split_name, wanted_files,
                    zip_bytes)

GEN_1_1 = '<book number="1"><chapter number="1"><verse number="1">a</verse></chapter></book>'


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.n = 0

    def write(self, data):
        self.n += 1
        path = os.path.join(self.dir.name, f"f{self.n}.xml")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def xml(self, body, wrap=True):
        if wrap:
            body = f"<testament>{body}</testament>"
        return self.write(f'<?xml version="1.0" encoding="UTF-8"?><bible>{body}</bible>'.encode())


def books_with(numbers, empty=()):
    books = [[] for _ in range(66)]
    for n in numbers:
        books[n - 1] = [[""]] if n in empty else [["t"]]
    return books


class ConvertTest(Base):
    def test_book_lands_at_its_canon_index(self):
        books, _ = convert(self.xml('<book number="40"><chapter number="1"><verse number="1">a</verse></chapter></book>'))
        self.assertEqual(len(books), 66)
        self.assertEqual(books[39], [["a"]])
        self.assertEqual(books[0], [])

    def test_gaps_are_filled(self):
        books, _ = convert(self.xml('<book number="1"><chapter number="2"><verse number="3">c</verse></chapter></book>'))
        self.assertEqual(books[0], [[], ["", "", "c"]])

    def test_text_is_joined_and_trimmed(self):
        books, _ = convert(self.xml('<book number="1"><chapter number="1"><verse number="1">  a\n <i>b</i>\u00a0c </verse></chapter></book>'))
        self.assertEqual(books[0][0][0], "a b c")

    def test_blank_verse_is_empty(self):
        books, _ = convert(self.xml('<book number="1"><chapter number="1"><verse number="1">\u00a0 </verse><verse number="2">b</verse></chapter></book>'))
        self.assertEqual(books[0][0], ["", "b"])

    def test_file_without_testament_level_converts(self):
        books, _ = convert(self.xml(GEN_1_1, wrap=False))
        self.assertEqual(books[0], [["a"]])

    def test_file_with_byte_order_mark_converts(self):
        path = self.write(b"\xef\xbb\xbf" + f'<?xml version="1.0" encoding="UTF-8"?><bible>{GEN_1_1}</bible>'.encode())
        books, _ = convert(path)
        self.assertEqual(books[0], [["a"]])

    def test_book_outside_the_canon_is_left_out_and_counted(self):
        books, odd = convert(self.xml(GEN_1_1
            + '<book number="67"><chapter number="1"><verse number="1">x</verse></chapter></book>'
            + '<book number="0"><chapter number="1"><verse number="1">x</verse></chapter></book>'))
        self.assertEqual(odd["books_outside_canon"], 2)
        self.assertEqual(len(books), 66)
        self.assertNotIn([["x"]], books)

    def test_book_that_wraps_books_is_dropped_and_counted(self):
        books, odd = convert(self.xml('<book number="40">'
            '<book number="40"><chapter number="1"><verse number="1">a</verse></chapter></book>'
            '<book number="41"><chapter number="1"><verse number="1">b</verse></chapter></book>'
            '</book>'))
        self.assertEqual(books[39], [["a"]])
        self.assertEqual(books[40], [["b"]])
        self.assertEqual(odd["books_nested"], 1)

    def test_wrapper_book_with_its_own_chapters_fails(self):
        path = self.xml('<book number="1"><chapter number="1"><verse number="1">a</verse></chapter>'
                        '<book number="2"><chapter number="2"><verse number="1">b</verse></chapter></book></book>')
        with self.assertRaises(ConvertError) as cm:
            convert(path)
        self.assertIn(path, str(cm.exception))

    def test_verse_below_its_chapter_level_fails(self):
        path = self.xml('<book number="1"><chapter number="1"><verse number="1">a</verse>'
                        '<p><verse number="2">b</verse></p></chapter></book>')
        with self.assertRaises(ConvertError) as cm:
            convert(path)
        self.assertIn(path, str(cm.exception))

    def test_bad_numbers_fail(self):
        bodies = [
            '<book number="1"><chapter number="1"><verse number="1-2">a</verse></chapter></book>',
            '<book number="1"><chapter number="1"><verse number="x">a</verse></chapter></book>',
            '<book number="1"><chapter number="1"><verse number="0">a</verse></chapter></book>',
            '<book number="1"><chapter number="0"><verse number="1">a</verse></chapter></book>',
            '<book number="1"><chapter number="1"><verse number="1">a</verse><verse number="1">b</verse></chapter></book>',
            '<book number="1"><chapter number="1"><verse number="1">a</verse></chapter><chapter number="1"><verse number="2">b</verse></chapter></book>',
            GEN_1_1 + '<book number="1"><chapter number="2"><verse number="1">b</verse></chapter></book>',
        ]
        for body in bodies:
            path = self.xml(body)
            with self.subTest(body=body), self.assertRaises(ConvertError) as cm:
                convert(path)
            self.assertIn(path, str(cm.exception))

    def test_malformed_xml_fails(self):
        path = self.write(b"<bible><book number=")
        with self.assertRaises(ConvertError) as cm:
            convert(path)
        self.assertIn(path, str(cm.exception))

    def test_file_with_no_text_fails(self):
        path = self.xml('<book number="1"><chapter number="1"><verse number="1"> </verse></chapter></book>')
        with self.assertRaises(ConvertError) as cm:
            convert(path)
        self.assertIn(path, str(cm.exception))


class CoverageTest(unittest.TestCase):
    def test_coverage(self):
        self.assertEqual(coverage(books_with(range(1, 67))), "full")
        self.assertEqual(coverage(books_with(range(40, 67))), "nt")
        self.assertEqual(coverage(books_with(range(40, 66))), "partial")
        self.assertEqual(coverage(books_with([19] + list(range(40, 67)))), "partial")
        self.assertEqual(coverage(books_with(range(1, 67), empty=[1])), "partial")


class ZipTest(unittest.TestCase):
    def test_zip_holds_one_json_and_is_stable(self):
        books = books_with([1])
        a = zip_bytes("ro_x", books)
        self.assertEqual(a, zip_bytes("ro_x", books))
        z = zipfile.ZipFile(io.BytesIO(a))
        self.assertEqual(z.namelist(), ["ro_x.json"])
        data = json.loads(z.read("ro_x.json"))
        self.assertEqual(len(data), 66)
        self.assertEqual(set(data[0]), {"chapters"})
        self.assertEqual(data[0]["chapters"], [["t"]])


LANGS = {"Romanian": {"code": "ro", "language": "Romanian"},
         "GermanLuther": {"code": "de", "language": "German", "version": "luther"},
         "Amharic": {"code": "am", "language": "Amharic"}}


class NameTest(Base):
    def test_split_name(self):
        self.assertEqual(split_name("Romanian2021Bible.xml"), ("Romanian", "2021"))
        self.assertEqual(split_name("RomanianBible.xml"), ("Romanian", ""))
        self.assertEqual(split_name("EnglishNIVBible.xml"), ("English", "NIV"))
        self.assertEqual(split_name("AdilabadGondiBible.xml"), ("AdilabadGondi", ""))
        self.assertEqual(split_name("RomaniCHERGASHBible.xml"), ("Romani", "CHERGASH"))
        self.assertEqual(split_name("GermanLuther1912Bible.xml"), ("GermanLuther", "1912"))

    def test_read_header_stops_at_the_bible_element(self):
        # malformed after the root tag, so reading the whole file would fail
        path = self.write('<?xml version="1.0" encoding="UTF-8"?><bible translation="T ©" link="L"><book number='.encode())
        self.assertEqual(read_header(path), {"translation": "T ©", "link": "L"})

    def test_short_name(self):
        self.assertEqual(short_name("https://www.bible.com/bible/126/GEN.19.NTR"), "NTR")
        self.assertEqual(short_name("https://bible.com/bible/126/GEN.19.NTR"), "NTR")
        self.assertEqual(short_name("https://www.bible.com/bible/1/GEN.1.%D0%91%D0%91%D0%9B"), "ББЛ")
        self.assertEqual(short_name("https://www.bible.com/bible/1/GEN.1.%25D0%2591"), "Б")
        self.assertEqual(short_name("https://www.bible.com/bible/1981/EPH.4.%25D8%25AA.%25D9%2583.%25D8%25B9"), "ت.ك.ع")
        self.assertEqual(short_name("https://www.bible.com/bible/877/MAT.1.BIBEL.HEUTE"), "BIBEL.HEUTE")
        self.assertEqual(short_name("https://www.bible.com/bible/126/GEN.19"), "")
        self.assertEqual(short_name("https://www.bible.com/bible/126"), "")
        self.assertEqual(short_name("https://biblehub.com/cro/acts/4.htm"), "")
        self.assertEqual(short_name("Cant Find"), "")

    def test_license_flag(self):
        self.assertIs(license_flag("Public Domain"), True)
        self.assertIs(license_flag("public domain, © 1912 X"), True)
        self.assertIs(license_flag("© 2021 Biblica, Inc. All rights reserved"), False)
        self.assertIs(license_flag("Licensed under Creative Commons Attribution"), False)
        self.assertIs(license_flag("Copyright 1998 X"), False)
        self.assertIs(license_flag("Rights Reserved"), False)
        self.assertIs(license_flag("Bible Society of Ethiopia"), None)
        self.assertIs(license_flag(""), None)


class ProposeTest(unittest.TestCase):
    def test_propose_from_bible_com(self):
        e = propose("Romanian2021Bible.xml",
                    {"language": "Romanian 2021 (Noua Traducere Românească)",
                     "status": "Copyright © 2021 Biblica, Inc.",
                     "link": "https://www.bible.com/bible/126/GEN.19.NTR"}, LANGS, [])
        self.assertEqual(set(e), {"code", "name", "abbreviation", "language", "public_domain",
                                  "copyright", "source", "release"})
        self.assertEqual((e["code"], e["abbreviation"], e["language"]), ("ro_ntr", "NTR", "Romanian"))
        self.assertEqual(e["name"], "Romanian 2021 (Noua Traducere Românească)")
        self.assertEqual(e["copyright"], "Copyright © 2021 Biblica, Inc.")
        self.assertEqual(e["public_domain"], False)
        self.assertEqual((e["source"], e["release"]), ("Romanian2021Bible.xml", "bibles-1"))

    def test_propose_short_name_code_drops_non_ascii_letters_and_digits(self):
        e = propose("Romanian2021Bible.xml", {"language": "x", "link": "https://www.bible.com/bible/1/GEN.1.NTR-ă2"}, LANGS, [])
        self.assertEqual((e["code"], e["abbreviation"]), ("ro_ntr2", "NTR-ă2"))

    def test_propose_short_name_with_a_dot(self):
        e = propose("Romanian2021Bible.xml", {"language": "x", "link": "https://www.bible.com/bible/877/MAT.1.BIBEL.HEUTE"}, LANGS, [])
        self.assertEqual((e["code"], e["abbreviation"]), ("ro_bibelheute", "BIBEL.HEUTE"))

    def test_propose_from_version_word_and_qualifier(self):
        e = propose("GermanLuther1912Bible.xml", {"translation": "German Luther 1912"}, LANGS, [])
        self.assertEqual((e["code"], e["abbreviation"]), ("de_luther1912", "luther1912"))
        e = propose("Romanian2021Bible.xml", {"translation": "x", "link": "Cant Find"}, LANGS, [])
        self.assertEqual((e["code"], e["abbreviation"]), ("ro_2021", "2021"))

    def test_propose_with_nothing_leaves_code_and_abbreviation_empty(self):
        e = propose("AmharicBible.xml", {"translation": "Amharic"}, LANGS, [])
        self.assertEqual((e["code"], e["abbreviation"]), ("", ""))

    def test_propose_keeps_a_native_short_name_and_leaves_the_code_empty(self):
        e = propose("AmharicBible.xml", {"translation": "Amharic", "link": "https://www.bible.com/bible/1/GEN.1.አማ"}, LANGS, [])
        self.assertEqual((e["code"], e["abbreviation"]), ("", "አማ"))

    def test_propose_falls_back_to_the_version_word_when_the_short_name_has_no_ascii(self):
        e = propose("GermanLuther1912Bible.xml", {"translation": "x", "link": "https://www.bible.com/bible/1/GEN.1.ЛЮ"}, LANGS, [])
        self.assertEqual((e["code"], e["abbreviation"]), ("de_luther1912", "ЛЮ"))

    def test_propose_on_a_taken_code_appends_the_qualifier_then_gives_up(self):
        taken = [{"code": "ro_ntr", "release": "bibles-1"}]
        attrs = {"language": "x", "link": "https://www.bible.com/bible/1/GEN.1.NTR"}
        self.assertEqual(propose("Romanian2016Bible.xml", attrs, LANGS, taken)["code"], "ro_ntr2016")
        taken.append({"code": "ro_ntr2016", "release": "bibles-1"})
        self.assertEqual(propose("Romanian2016Bible.xml", attrs, LANGS, taken)["code"], "")

    def test_propose_fixed_codes(self):
        langs = LANGS | {"English": {"code": "en", "language": "English"}}
        attrs = {"translation": "x", "link": "https://www.bible.com/bible/1/GEN.1.NTR"}
        self.assertEqual(propose("RomanianBible.xml", attrs, langs, [])["code"], "ro_vdc")
        self.assertEqual(propose("EnglishKJBible.xml", attrs, langs, [])["code"], "en_kjv")

    def test_propose_name_and_copyright_order(self):
        e = propose("RomanianBible.xml", {"bible": "Iban (Bup Kudus)", "translation": "© 2011 BSM",
                                          "status": "S", "info": "I", "site": "W"}, LANGS, [])
        self.assertEqual(e["name"], "Iban (Bup Kudus)")
        self.assertEqual(e["copyright"], "S I © 2011 BSM")
        e = propose("RomanianBible.xml", {"translation": "  Gondi - No Year "}, LANGS, [])
        self.assertEqual((e["name"], e["copyright"], e["public_domain"]), ("Gondi", "", None))
        e = propose("RomanianBible.xml", {"translation": "t", "language": "l", "name": "n", "title": "x",
                                          "info": "5", "version": "4", "copyright": "3",
                                          "Copyright": "2", "status": "1"}, LANGS, [])
        self.assertEqual((e["name"], e["copyright"]), ("x", "1 2 3 4 5"))
        e = propose("RomanianBible.xml", {"translation": "t", "language": "l", "name": "n"}, LANGS, [])
        self.assertEqual(e["name"], "n")
        e = propose("RomanianBible.xml", {"translation": "t", "language": "l"}, LANGS, [])
        self.assertEqual(e["name"], "l")

    def test_propose_public_domain(self):
        e = propose("RomanianBible.xml", {"translation": "t", "status": "Public Domain"}, LANGS, [])
        self.assertIs(e["public_domain"], True)

    def test_propose_fills_a_release_to_900_then_opens_the_next(self):
        full = [{"code": f"ro_a{i}", "release": "bibles-1"} for i in range(899)]
        self.assertEqual(propose("Romanian2021Bible.xml", {"language": "x"}, LANGS, full)["release"], "bibles-1")
        full.append({"code": "ro_a899", "release": "bibles-1"})
        self.assertEqual(propose("Romanian2021Bible.xml", {"language": "x"}, LANGS, full)["release"], "bibles-2")

    def test_propose_stem_row_wins_over_the_prefix_row(self):
        langs = LANGS | {"Romanian2021": {"code": "gag", "language": "Gagauz", "version": "yeni"}}
        e = propose("Romanian2021Bible.xml", {"translation": "x"}, langs, [])
        self.assertEqual((e["code"], e["abbreviation"], e["language"]), ("gag_yeni2021", "yeni2021", "Gagauz"))

    def test_propose_without_a_stem_row_falls_back_to_the_prefix_row(self):
        langs = LANGS | {"Romanian2021": {"code": "gag", "language": "Gagauz"}}
        e = propose("Romanian2016Bible.xml", {"translation": "x"}, langs, [])
        self.assertEqual((e["code"], e["language"]), ("ro_2016", "Romanian"))

    def test_propose_unknown_prefix_raises_key_error(self):
        with self.assertRaises(KeyError):
            propose("KlingonBible.xml", {"translation": "x"}, LANGS, [])


GOOD = {"code": "ro_ntr", "name": "n", "abbreviation": "NTR", "language": "Romanian",
        "public_domain": None, "copyright": "", "source": "a.xml", "release": "bibles-1"}


def entry(n, **kw):
    return GOOD | {"code": f"ro_a{n:04}", "source": f"{n}.xml"} | kw


class CheckTest(unittest.TestCase):
    def test_good_index_passes(self):
        self.assertEqual(check([GOOD], LANGS), [])
        self.assertEqual(check([GOOD | {"public_domain": True}], LANGS), [])
        self.assertEqual(check([GOOD | {"public_domain": False}], LANGS), [])
        self.assertEqual(check([entry(i) for i in range(900)] + [entry(900, release="bibles-2")], LANGS), [])
        self.assertEqual(check([entry(1, language="German", code="de_a"), entry(2)], LANGS), [])

    def test_each_problem_gives_one_message(self):
        no_name = dict(GOOD)
        del no_name["name"]
        bad = {
            "code pattern": [GOOD | {"code": "ro-ntr"}],
            "empty code": [GOOD | {"code": ""}],
            "unknown language": [GOOD | {"code": "xx_ntr"}],
            "repeated code": [entry(1, code="ro_x"), entry(2, code="ro_x")],
            "repeated source": [entry(1, source="s.xml"), entry(2, source="s.xml")],
            "empty name": [GOOD | {"name": ""}],
            "empty abbreviation": [GOOD | {"abbreviation": ""}],
            "missing key": [no_name],
            "missing copyright": [{k: v for k, v in GOOD.items() if k != "copyright"}],
            "empty public_domain": [GOOD | {"public_domain": ""}],
            "text public_domain": [GOOD | {"public_domain": "true"}],
            "number public_domain": [GOOD | {"public_domain": 0}],
            "full release": [entry(i) for i in range(901)],
            "by code": [entry(2), entry(1)],
            "by language": [entry(1), entry(2, language="German", code="de_a")],
        }
        for what, index in bad.items():
            with self.subTest(what):
                self.assertEqual(len(check(index, LANGS)), 1, check(index, LANGS))


class PublishTest(unittest.TestCase):
    def test_plan_publish(self):
        up, gone = plan_publish({"a.zip": "1", "b.zip": "2", "c.zip": "3"},
                                {"a.zip": "1", "b.zip": "9", "old.zip": "4"})
        self.assertEqual((up, gone), (["b.zip", "c.zip"], ["old.zip"]))

    def test_wanted_files(self):
        index = [entry(1, code="ro_b"), entry(2, code="ro_a"), entry(3, code="ro_c", release="bibles-2")]
        self.assertEqual(wanted_files(index), {"bibles-1": ["ro_a.zip", "ro_b.zip"], "bibles-2": ["ro_c.zip"]})

    def test_gh_waits_a_minute_when_the_rate_limit_lookup_fails(self):
        runs = [subprocess.CompletedProcess([], 1, "", "API rate limit exceeded"),
                subprocess.CompletedProcess([], 1, "", "boom"),
                subprocess.CompletedProcess([], 0, "done", "")]
        with mock.patch("bibles.subprocess.run", side_effect=runs), mock.patch("bibles.time.sleep") as sleep:
            self.assertEqual(_gh("release", "list"), "done")
        sleep.assert_called_once_with(60)

    def test_gh_waits_a_minute_when_the_rate_limit_lookup_fails_with_a_number(self):
        runs = [subprocess.CompletedProcess([], 1, "", "API rate limit exceeded"),
                subprocess.CompletedProcess([], 1, "0", "boom"),
                subprocess.CompletedProcess([], 0, "done", "")]
        with mock.patch("bibles.subprocess.run", side_effect=runs), mock.patch("bibles.time.sleep") as sleep:
            self.assertEqual(_gh("release", "list"), "done")
        sleep.assert_called_once_with(60)


def bible_xml(body=GEN_1_1, **attrs):
    head = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f'<?xml version="1.0" encoding="UTF-8"?><bible{head}>{body}</bible>'.encode()


class CommandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        self.beblia = os.path.join(tmp.name, "beblia")
        self.out = os.path.join(tmp.name, "out")
        os.makedirs(os.path.join(self.repo, "bibles"))
        os.makedirs(self.beblia)
        self.index_path = os.path.join(self.repo, "bibles", "index.json")
        with open(os.path.join(self.repo, "bibles", "languages.json"), "w") as f:
            json.dump(LANGS, f)

    def put(self, name, data):
        with open(os.path.join(self.beblia, name), "wb") as f:
            f.write(data)

    def set_index(self, index):
        with open(self.index_path, "w") as f:
            json.dump(index, f)

    def read_index(self):
        with open(self.index_path, encoding="utf-8") as f:
            return f.read()

    def test_discover_adds_only_new_files_and_keeps_entries(self):
        edited = GOOD | {"code": "ro_zzz", "name": "Editată", "source": "Romanian2021Bible.xml"}
        self.set_index([edited])
        self.put("Romanian2021Bible.xml", bible_xml(translation="x"))
        self.put("RomanianBible.xml", bible_xml(translation="Cornilescu", status="Public Domain"))
        self.put("notes.txt", b"not a bible")
        self.assertEqual(discover(self.beblia, self.repo), 1)
        raw = self.read_index()
        index = json.loads(raw)
        self.assertEqual([e["code"] for e in index], ["ro_vdc", "ro_zzz"])
        self.assertEqual(index[1], edited)
        self.assertEqual((index[0]["source"], index[0]["public_domain"]), ("RomanianBible.xml", True))
        self.assertIn("Editată", raw)
        self.assertEqual(discover(self.beblia, self.repo), 0)
        self.assertEqual(self.read_index(), raw)

    def test_discover_sorts_empty_codes_by_source(self):
        blank = GOOD | {"code": "", "language": "Amharic"}
        self.set_index([blank | {"source": "AmharicZBible.xml"}, blank | {"source": "AmharicABible.xml"}])
        for name in ("AmharicZBible.xml", "AmharicABible.xml", "AmharicBible.xml"):
            self.put(name, bible_xml(translation="x"))
        self.assertEqual(discover(self.beblia, self.repo), 1)
        index = json.loads(self.read_index())
        self.assertEqual([e["code"] for e in index], ["", "", ""])
        self.assertEqual([e["source"] for e in index], ["AmharicABible.xml", "AmharicBible.xml", "AmharicZBible.xml"])

    def test_discover_fails_on_a_missing_source_and_on_an_unknown_prefix(self):
        self.set_index([GOOD | {"source": "GoneBible.xml"}, entry(1, source="LostBible.xml")])
        before = self.read_index()
        with self.assertRaises(SystemExit) as cm:
            discover(self.beblia, self.repo)
        self.assertIn("GoneBible.xml", str(cm.exception))
        self.assertIn("LostBible.xml", str(cm.exception))
        self.assertEqual(self.read_index(), before)
        self.set_index([GOOD | {"source": "KlingonBible.xml"}])
        before = self.read_index()
        self.put("RomanianBible.xml", bible_xml(translation="x"))
        self.put("KlingonBible.xml", bible_xml(translation="x"))
        self.put("VulcanBible.xml", bible_xml(translation="x"))
        with self.assertRaises(SystemExit) as cm:
            discover(self.beblia, self.repo)
        self.assertIn("KlingonBible.xml", str(cm.exception))
        self.assertIn("VulcanBible.xml", str(cm.exception))
        self.assertEqual(self.read_index(), before)
        with open(os.path.join(self.repo, "bibles", "languages.json"), "w") as f:
            json.dump(LANGS | {"Klingon2020": {"code": "tlh", "language": "Klingon"}}, f)
        self.put("Klingon2020Bible.xml", bible_xml(translation="x"))
        with self.assertRaises(SystemExit) as cm:
            discover(self.beblia, self.repo)
        self.assertIn("VulcanBible.xml", str(cm.exception))
        self.assertNotIn("Klingon2020Bible.xml", str(cm.exception))

    def test_build_writes_zips_and_the_public_index(self):
        self.set_index([GOOD | {"source": "Romanian2021Bible.xml"}])
        outside = '<book number="67"><chapter number="1"><verse number="1">x</verse></chapter></book>'
        self.put("Romanian2021Bible.xml", bible_xml(GEN_1_1 + outside))
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            build(self.beblia, self.out, self.repo, base_url="http://h/x")
        self.assertIn("books_outside_canon: 1", stdout.getvalue())
        with zipfile.ZipFile(os.path.join(self.out, "bibles-1", "ro_ntr.zip")) as z:
            self.assertEqual(z.namelist(), ["ro_ntr.json"])
        with open(os.path.join(self.out, "bibles.json"), encoding="utf-8") as f:
            public = json.load(f)
        self.assertEqual(len(public), 1)
        self.assertEqual(public[0]["url"], "http://h/x/bibles-1/ro_ntr.zip")
        self.assertEqual(public[0]["coverage"], "partial")
        self.assertNotIn("source", public[0])
        self.assertNotIn("release", public[0])
        self.assertEqual(public[0]["code"], "ro_ntr")

    def test_build_names_a_bad_file_and_fails(self):
        self.set_index([GOOD | {"source": "Romanian2021Bible.xml"}])
        self.put("Romanian2021Bible.xml", b"<bible><book number=")
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr), \
                self.assertRaises(ConvertError):
            build(self.beblia, self.out, self.repo, base_url="http://h/x")
        self.assertIn("Romanian2021Bible.xml", stderr.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.out, "bibles.json")))

    def test_build_names_a_file_it_cannot_write(self):
        self.set_index([GOOD | {"source": "Romanian2021Bible.xml"}])
        self.put("Romanian2021Bible.xml", bible_xml())
        os.makedirs(self.out)
        open(os.path.join(self.out, "bibles-1"), "w").close()  # a file where the release folder goes
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr), \
                self.assertRaises(OSError):
            build(self.beblia, self.out, self.repo, base_url="http://h/x")
        self.assertIn("Romanian2021Bible.xml", stderr.getvalue())

    def test_build_refuses_an_index_that_fails_check(self):
        self.set_index([GOOD | {"code": "", "source": "Romanian2021Bible.xml"}])
        self.put("Romanian2021Bible.xml", bible_xml())
        with self.assertRaises(SystemExit):
            build(self.beblia, self.out, self.repo, base_url="http://h/x")
        self.assertFalse(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
