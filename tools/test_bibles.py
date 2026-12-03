import io
import json
import os
import tempfile
import unittest
import zipfile

from bibles import (ConvertError, check, convert, coverage, license_flag, propose, read_header,
                    short_name, split_name, zip_bytes)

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


if __name__ == "__main__":
    unittest.main()
