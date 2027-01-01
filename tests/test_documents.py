"""The document server: protocol, safety and search quality. Run: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "documents.py"
EXAMPLE = ROOT / "example" / "documents"
sys.path.insert(0, str(SERVER.parent))
import documents  # noqa: E402


class Client:
    def __init__(self, *folders):
        self.child = subprocess.Popen([sys.executable, str(SERVER), *map(str, folders)], text=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def raw(self, line):
        self.child.stdin.write(line + "\n")
        self.child.stdin.flush()
        return json.loads(self.child.stdout.readline())

    def ask(self, method, **params):
        return self.raw(json.dumps({"jsonrpc": "2.0", "id": 7, "method": method, "params": params}))

    def tool(self, name, **arguments):
        result = self.ask("tools/call", name=name, arguments=arguments)["result"]
        return result["content"][0]["text"], result["isError"]

    def close(self):
        self.child.stdin.close()
        self.child.wait(5)
        self.child.stdout.close()


class Protocol(unittest.TestCase):
    def setUp(self):
        self.client = Client(EXAMPLE)
        self.addCleanup(self.client.close)

    def test_handshake_and_tools(self):
        hello = self.client.ask("initialize", protocolVersion="2025-06-18")["result"]
        self.assertEqual(hello["protocolVersion"], "2025-06-18")
        tools = self.client.ask("tools/list")["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["search_documents", "read_document", "list_documents"])
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))

    def test_a_notification_gets_no_answer(self):
        self.client.child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.assertEqual(self.client.ask("ping")["result"], {})

    def test_bad_requests_do_not_stop_it(self):
        self.assertEqual(self.client.raw("not json")["error"]["code"], -32700)
        self.assertEqual(self.client.ask("made/up")["error"]["code"], -32601)
        for name, given in (("search_documents", {"queries": []}), ("search_documents", {"queries": ["x" * 201]}),
                            ("search_documents", {"queries": ["rent"], "limit": 99}),
                            ("search_documents", {"queries": ["rent"], "path": "/"}), ("nothing", {}),
                            ("read_document", {"file": "../../etc/passwd"}),
                            ("read_document", {"file": "documents/house/lease.md", "start": 0})):
            self.assertTrue(self.client.tool(name, **given)[1], (name, given))
        self.assertIn("1,480", self.client.tool("search_documents", queries=["security deposit"])[0])

    def test_line_numbers_are_the_real_ones(self):
        text, _ = self.client.tool("search_documents", queries=["security deposit"], limit=1)
        ref = text.split("[", 1)[1].split("]", 1)[0]
        name, _, span = ref.rpartition(":")
        start, end = map(int, span.split("-"))
        lines = (EXAMPLE / name.split("/", 1)[1]).read_text().split("\n")
        self.assertIn("1,480", "\n".join(lines[start - 1:end]))
        self.assertIn("1,480", self.client.tool("read_document", file=name, start=start, end=end)[0])

    def test_without_a_folder_it_says_what_to_do(self):
        client = Client("documents=", "memory=${user_config.memory_folder}")
        self.addCleanup(client.close)
        text, failed = client.tool("list_documents")
        self.assertTrue(failed)
        self.assertIn("No folder has been chosen", text)

    def test_words_found_nowhere_are_named(self):
        text, _ = self.client.tool("search_documents", queries=["wifi password"])
        self.assertIn("In no document: password, wifi", text)


class InAFolder(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.outside = Path(box.name, "outside")
        self.root = Path(box.name, "notes")
        self.outside.mkdir()
        self.root.mkdir()

    def search(self, library, *queries):
        library.refresh()
        return library.search(list(queries), 5)[0]


class Folders(InAFolder):
    def test_it_stays_inside_the_folder(self):
        (self.outside / "secret.md").write_text("The code is swordfish.")
        os.symlink(self.outside / "secret.md", self.root / "link.md")
        os.symlink(self.outside, self.root / "folder")
        (self.root / ".hidden.md").write_text("swordfish")
        (self.root / ".private").mkdir()
        (self.root / ".private" / "a.md").write_text("swordfish")
        (self.root / "keys.env").write_text("swordfish")
        self.assertEqual(self.search(documents.Library([str(self.root)]), "swordfish"), [])

    def test_changes_are_seen_without_a_restart(self):
        library = documents.Library([str(self.root)])
        note = self.root / "a.md"
        note.write_text("The meeting is on Tuesday.")
        self.assertEqual(len(self.search(library, "meeting")), 1)
        time.sleep(0.01)
        note.write_text("Nothing here any more, only gardening.")
        self.assertEqual(self.search(library, "meeting"), [])
        note.unlink()
        self.assertEqual(self.search(library, "gardening"), [])

    def test_accents_plurals_and_word(self):
        (self.root / "a.md").write_text("Les dépôts de garantie sont rendus.")
        with zipfile.ZipFile(self.root / "b.docx", "w") as box:
            box.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml'
                         '/2006/main"><w:body><w:p><w:r><w:t>Invoices are paid in June.</w:t></w:r></w:p></w:body>'
                         '</w:document>')
        library = documents.Library([str(self.root)])
        self.assertEqual(self.search(library, "depot")[0][0], "notes/a.md")
        self.assertEqual(self.search(library, "invoice")[0][0], "notes/b.docx")

    def test_unreadable_files_are_reported(self):
        (self.root / "bad.docx").write_bytes(b"not a zip")
        (self.root / "data.txt").write_bytes(b"a\0b")
        library = documents.Library([str(self.root)])
        text = documents.call(library, "list_documents", {})
        self.assertIn("0 documents", text)
        self.assertIn("data.txt: not a text file", text)
        self.assertIn("bad.docx", text)

    def test_code_and_tables_stay_whole(self):
        code = "```\n" + "# not a heading\nprint(1)\n\n" * 60 + "```"
        parts = documents.split("# Title\n\n" + code)
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0][2], "Title")


class Attacks(InAFolder):
    """Each of these broke an earlier version. Found by Codex on 1 January 2027."""

    def test_a_folder_swapped_for_a_link_is_refused(self):
        (self.outside / "secret.md").write_text("The code is swordfish.")
        library = documents.Library([str(self.root)])
        self.root.rename(self.root.with_name("old"))
        os.symlink(self.outside, self.root)
        with self.assertRaises(documents.Refused):
            self.search(library, "swordfish")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no pipes here")
    def test_a_pipe_does_not_block_it(self):
        os.mkfifo(self.root / "waiting.txt")
        self.assertEqual(self.search(documents.Library([str(self.root)]), "anything"), [])

    def test_a_giant_heading_stays_small_in_memory(self):
        (self.root / "a.md").write_text("# " + " ".join(f"word{n}" for n in range(400)) + "".join(f"\n## s{n}\ntext\n" for n in range(400)))
        library = documents.Library([str(self.root)])
        library.refresh()
        self.assertLess(sum(map(len, library.postings.values())), 30_000)

    def test_one_damaged_word_file_does_not_hide_the_others(self):
        (self.root / "good.md").write_text("The meeting is on Tuesday.")
        with zipfile.ZipFile(self.root / "bad.docx", "w") as box:
            box.writestr("word/document.xml", '<?xml version="1.0" encoding="invalid-xyz"?><a/>')
        library = documents.Library([str(self.root)])
        self.assertEqual(len(self.search(library, "meeting")), 1)
        self.assertIn("notes/bad.docx", library.skipped)

    def test_broken_html_is_read_quickly(self):
        (self.root / "a.html").write_text("<script>" * 16_000 + "x")
        began = time.monotonic()
        documents.Library([str(self.root)]).refresh()
        self.assertLess(time.monotonic() - began, 1)

    def test_lines_of_a_web_page_are_those_of_the_file(self):
        library = documents.Library([f"files={EXAMPLE}"])
        found = self.search(library, "resurfacing")[0]
        lines = (EXAMPLE / "club/committee-march.html").read_text().split("\n")
        self.assertIn("resurfacing", "\n".join(lines[found[1] - 1:found[2]]))

    def test_a_heading_is_part_of_its_passage(self):
        (self.root / "a.md").write_text("# Parking\n\nSpace 14.\n\n## Visitors\n")
        library = documents.Library([str(self.root)])
        self.assertEqual(self.search(library, "parking")[0][1:3], (1, 4))
        self.assertEqual(self.search(library, "visitors")[0][1:3], (5, 5))

    def test_a_change_is_seen_even_if_the_date_is_put_back(self):
        note = self.root / "a.md"
        note.write_text("old")
        before = note.stat()
        library = documents.Library([str(self.root)])
        library.refresh()
        note.write_text("new")
        os.utime(note, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(len(self.search(library, "new")), 1)


class Quality(unittest.TestCase):
    """20 questions on invented files, 18 with an answer. Asked once, then with two more wordings."""

    @classmethod
    def setUpClass(cls):
        cls.library = documents.Library([f"files={EXAMPLE}"])
        cls.library.refresh()
        cls.questions = json.loads((ROOT / "tests" / "questions.json").read_text())

    def score(self, wordings):
        first, top, rank, missed = 0, 0, 0.0, []
        known = [q for q in self.questions if q["file"]]
        for q in known:
            found, _ = self.library.search(wordings(q), 3)
            places = [n for n, p in enumerate(found, 1) if p[0] == "files/" + q["file"] and q["has"] in p[4]]
            first += places[:1] == [1]
            top += bool(places)
            rank += 1 / places[0] if places else 0
            if not places:
                missed.append(q["ask"])
        return first, top, round(rank / len(known), 2), len(known), missed

    def test_more_wordings_find_more(self):
        once = self.score(lambda q: [q["ask"]])
        several = self.score(lambda q: [q["ask"], *q["also"]])
        print(f"\none wording:    first {once[0]}/{once[3]}, top 3 {once[1]}/{once[3]}, MRR@3 {once[2]}, missed {once[4]}")
        print(f"three wordings: first {several[0]}/{several[3]}, top 3 {several[1]}/{several[3]}, MRR@3 {several[2]}, "
              f"missed {several[4]}")
        self.assertGreater(several[1], once[1])
        self.assertGreaterEqual(several[1], 17)

    def test_absent_answers_are_flagged(self):
        for q in self.questions:
            if not q["file"]:
                _, missing = self.library.search([q["ask"], *q["also"]], 3)
                self.assertTrue(set(q["absent"]) <= set(missing), (q["ask"], missing))


if __name__ == "__main__":
    unittest.main()
