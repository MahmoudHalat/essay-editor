"""Run: python3 scripts/test_essay.py"""
import json, sys, tempfile, unittest, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import essay

FILES = Path(__file__).resolve().parent.parent / "evals" / "files"
kinds = lambda t: {f["kind"] for f in essay.scan(t)["flags"]}
PAD = " The clerk opened the office at nine and the first people were already waiting on the steps outside."

class Scan(unittest.TestCase):
    def test_draft_flagged_author_sample_not(self):
        d, s = (essay.scan(essay.read(FILES / f"ferry-{n}.md")) for n in ("draft", "sample"))
        self.assertGreater(d["fix_per_1000_words"], 15); self.assertLess(s["fix_per_1000_words"], 4)
    def test_quotations_left_alone(self):
        self.assertNotIn("stock AI phrase", kinds('He said "we live in a fast-paced world" and sat down again by the stove.' + PAD))
    def test_hidden_and_lookalike(self):
        k = kinds("The coun\u200bcil met, and the c\u0430t slept through every word of the long meeting." + PAD)
        self.assertTrue(any(x.startswith("hidden") for x in k)); self.assertIn("look-alike letter from another alphabet", k)
    def test_no_raw_patterns_in_output(self):
        for f in essay.scan(essay.read(FILES / "ferry-draft.md"))["flags"]: self.assertNotIn("\\b", f["quote"])
    def test_missing_footnotes(self):
        self.assertTrue(any("footnote" in s for s in essay.scan("The council met.[^1]" + PAD)["shape"]))
    def test_line_numbers(self):
        t = "One plain line." + PAD + "\n\nThis changes nothing, but the stakes are high." + PAD
        self.assertEqual([f["line"] for f in essay.scan(t)["flags"] if f["kind"] == "stock AI phrase"], [3])

class Compare(unittest.TestCase):
    def test_identical_is_clean(self):
        t = essay.read(FILES / "ferry-draft.md"); r = essay.compare(t, t)
        self.assertEqual(r["author's sentences"]["unchanged %"], 100)
        for k in ("numbers lost", "numbers added", "names added", "new sentences", "paragraphs moved", "sentences where certainty or meaning may have moved"): self.assertEqual(r[k], [], k)
    def test_certainty(self):
        r = essay.compare("The new schedule may have reduced the number of riders on the island boat.", "The new schedule has reduced the number of riders on the island boat.")
        self.assertIn("hedge removed", r["sentences where certainty or meaning may have moved"][0]["check"])
    def test_negation(self):
        r = essay.compare("I am not against a faster boat for the island in the winter.", "I am against a faster boat for the island in the winter.")
        self.assertIn("not", r["sentences where certainty or meaning may have moved"][0]["check"])
    def test_number_and_quote(self):
        r = essay.compare('It cost $1.2 million, and she said "we never asked for this boat" at the time.', 'It cost $1.7 million, and she said "we never wanted this boat" at the time.')
        self.assertEqual(r["numbers lost"], ["$1.2 million"]); self.assertEqual(len(r["quotations lost or altered"]), 1)

    def test_number_reused(self):
        r = essay.compare("Replacing the vessel would save $1.7 million every year according to the authority.", "The passenger boat still needs a subsidy of $1.7 million from taxpayers.")
        self.assertEqual(r["numbers now used differently"], ["$1.7 million"])
    def test_only_the_moved_paragraph_is_reported(self):
        ps = [f"Paragraph about {w} tells the reader that {w} arrived on the island in the spring with the usual trouble." for w in ("alpha", "bravo", "cargo", "delta", "eagle")]
        self.assertEqual(len(essay.compare("\n\n".join(ps), "\n\n".join(ps[1:] + ps[:1]))["paragraphs moved"]), 1)

class Files(unittest.TestCase):
    def test_docx_footnotes_and_tracked_changes(self):
        ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.docx"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("word/document.xml", f'<w:document {ns}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Title</w:t></w:r></w:p><w:p><w:r><w:t>Body</w:t></w:r><w:del><w:r><w:delText> old</w:delText></w:r></w:del><w:ins><w:r><w:t> new</w:t></w:r></w:ins><w:r><w:footnoteReference w:id="2"/></w:r></w:p></w:body></w:document>')
                z.writestr("word/footnotes.xml", f'<w:footnotes {ns}><w:footnote w:type="separator" w:id="0"/><w:footnote w:id="2"><w:p><w:r><w:t>Source.</w:t></w:r></w:p></w:footnote></w:footnotes>')
            self.assertEqual(essay.read(p), "# Title\n\nBody new[^2]\n\n[^2]: Source.\n")
    def test_short_sample_is_low_confidence(self):
        self.assertIn("low", essay.build_voice([essay.read(FILES / "ferry-sample.md")])["confidence"])

if __name__ == "__main__": unittest.main()
