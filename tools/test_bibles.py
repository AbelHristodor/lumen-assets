import io
import json
import os
import tempfile
import unittest
import zipfile

from bibles import ConvertError, convert, coverage, zip_bytes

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


if __name__ == "__main__":
    unittest.main()
