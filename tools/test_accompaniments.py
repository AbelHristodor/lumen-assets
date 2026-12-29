import json
import unittest

from accompaniments import batches, build_index, dump_index, to_upload

INDEX = {"code": "ro_x", "files": [{"name": "001", "bytes": 10}, {"name": "002", "bytes": 20}]}


class IndexTest(unittest.TestCase):
    def test_a_file_with_no_hymn_is_left_out(self):
        index, skipped = build_index("ro_x", {"001": 10, "921": 30}, {"001"})
        self.assertEqual([f["name"] for f in index["files"]], ["001"])
        self.assertEqual(skipped, ["921"])

    def test_files_are_sorted_and_keep_their_size(self):
        index, _ = build_index("ro_x", {"664b": 3, "002": 2, "664a": 1}, {"002", "664a", "664b"})
        self.assertEqual(index, {"code": "ro_x", "files": [
            {"name": "002", "bytes": 2}, {"name": "664a", "bytes": 1}, {"name": "664b", "bytes": 3}]})

    def test_an_unsafe_name_fails(self):
        for code, name in (("ro_x", "../001"), ("ro_x", "0 1"), ("../ro", "001")):
            with self.subTest(code=code, name=name), self.assertRaises(SystemExit):
                build_index(code, {name: 1}, {name})

    def test_dump_reads_back(self):
        self.assertEqual(json.loads(dump_index(INDEX)), INDEX)


class UploadTest(unittest.TestCase):
    def test_same_size_is_skipped_and_another_size_is_uploaded(self):
        names = to_upload(INDEX, {"001.mp3": 10, "002.mp3": 99})
        self.assertEqual(names, ["002.mp3", "index.json"])

    def test_an_empty_release_gets_every_file_and_the_index_last(self):
        self.assertEqual(to_upload(INDEX, {}), ["001.mp3", "002.mp3", "index.json"])
        self.assertEqual(to_upload(INDEX, {"index.json": 5, "001.mp3": 10, "002.mp3": 20}), ["index.json"])

    def test_batches(self):
        self.assertEqual(batches(["a", "b", "c"], 2), [["a", "b"], ["c"]])


if __name__ == "__main__":
    unittest.main()
