# Copyright 2025-present Alexandre Gomiero de Oliveira
# SPDX-License-Identifier: Apache-2.0
"""Public CLI regression tests using only synthetic conversations."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "splitter2.py"
FIXTURES = ROOT / "test" / "fixtures"
MD = FIXTURES / "synthetic-inst001-corpus.md"
JSON = FIXTURES / "synthetic-ai-exporter.json"


def message(role, text, identifier=None, time=None):
    item = {"role": role, "contents": [{"type": "text", "content": text}]}
    if identifier is not None:
        item["id"] = identifier
    if time is not None:
        item["created_at"] = time
    return item


class SplitterCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("REBORN_ROOT", "REBORN_CONFIG", "PYTHONPATH", "PYTHONHOME")}
        self.env["PYTHONIOENCODING"] = "utf-8"

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, str(SRC), *map(str, args)],
                              cwd=self.cwd, env=self.env, capture_output=True,
                              text=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc

    def json_input(self, records, name="conversation.json"):
        path = self.cwd / name
        path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        return path

    def md_input(self, text, name="conversation.md"):
        path = self.cwd / name
        path.write_text(text, encoding="utf-8")
        return path

    def read_map(self, source, count, output=None):
        path = output or self.cwd / (source.stem + "-map.md")
        text = path.read_text(encoding="utf-8")
        self.assertIn(f"**Total prompts:** {count}", text)
        links = re.findall(r"(?m)^\*\*Link:\*\* \[Slide \d+\]\(([^)]+)\)", text)
        self.assertEqual(len(links), count)
        slides = [path.parent / unquote(link) for link in links]
        self.assertEqual(len(set(slides)), count)
        self.assertEqual(set(slides), set((path.parent / "slides").glob("*.md")))
        for slide in slides:
            self.assertTrue(slide.is_file(), slide)
        return text, slides

    def body(self, slide):
        return slide.read_text(encoding="utf-8").split("-" * 79 + "\n\n", 1)[1]

    def assert_md_ground(self, text, slides):
        original = MD.read_text(encoding="utf-8").splitlines(keepends=True)
        for slide, (n, first, last) in zip(slides, [(1, 3, 18), (2, 19, 25), (3, 26, 29)]):
            self.assertIn(f"**Lines:** {first}\u2013{last}", text)
            self.assertEqual(slide.name, f"{MD.stem}-slide-s{n}-ln{first}.md")
            header = slide.read_text(encoding="utf-8")
            self.assertIn(f"**LINE:** {first}", header)
            self.assertIn(str(MD.resolve()), header)
            self.assertEqual(self.body(slide), "".join(original[first-1:last]))
        self.assertIn('**User:** "Alpha question."', text)
        self.assertIn('**Assistant:** "First answer line. Second answer line. Third answer line."', text)
        self.assertNotIn("Fourth answer line.", text)
        self.assertIn('**Assistant:** ""', text)

    def test_md_only(self):
        proc = self.cli("--md", MD)
        text, slides = self.read_map(MD, 3)
        self.assert_md_ground(text, slides)
        self.assertNotIn("**JSON ID:**", text)
        for slide in slides:
            self.assertNotIn("**JSON ID:**", slide.read_text(encoding="utf-8"))
        self.assertEqual(proc.stderr, "")

    def test_json_only(self):
        proc = self.cli("--json", JSON)
        text, slides = self.read_map(JSON, 2)
        self.assertIn("**JSON Index:** 0", text)
        self.assertIn("**JSON Index:** 2", text)
        self.assertIn("**JSON ID:** u-101", text)
        self.assertIn("**JSON ID:** u-102", text)
        self.assertNotIn("**Lines:**", text)
        self.assertEqual([p.name for p in slides],
                         [f"{JSON.stem}-slide-s1-idx0.md", f"{JSON.stem}-slide-s2-idx2.md"])
        self.assertIn("Alpha question.\nExtra prompt detail.", self.body(slides[0]))
        self.assertIn("Fourth answer line.", self.body(slides[0]))
        self.assertIn("Different exported text.", self.body(slides[1]))
        self.assertIn("**JSON INDEX:** 2", slides[1].read_text(encoding="utf-8"))
        self.assertEqual(proc.stderr, "")

    def test_combined_md_is_ground(self):
        proc = self.cli("--md", MD, "--json", JSON)
        text, slides = self.read_map(MD, 3)
        self.assert_md_ground(text, slides)
        self.assertEqual(re.findall(r"(?m)^\*\*JSON ID:\*\* (.+?)\s*$", text),
                         ["u-101", "u-102 (*)", "N/A"])
        self.assertEqual(text.count("ID association has a matching caveat"), 1)
        self.assertIn("**JSON ID:** u-102 (*)", slides[1].read_text(encoding="utf-8"))
        self.assertNotIn("Different exported text.", text)
        self.assertIn("Matched IDs: 2/3", proc.stdout)
        self.assertIn("Prompt 2, line 19: text mismatch", proc.stderr)
        self.assertIn("Prompt 3, line 26: no match", proc.stderr)
        self.assertNotIn("Different exported text.", proc.stderr)

    def test_json_grouping_original_indices_and_missing_metadata(self):
        records = [message("assistant", "Orphan"),
                   message("user", "Unanswered"),
                   message("user", "Second", 0),
                   message("assistant", "Answer one"),
                   {"role": "tool", "contents": []},
                   {"role": "assistant", "contents": [
                       {"type": "markdown", "content": "**Answer two**"},
                       {"type": "image", "content": "IGNORE_ME"}]}]
        path = self.json_input({"messages": records})
        self.cli("--json", path)
        text, slides = self.read_map(path, 2)
        self.assertIn("**JSON Index:** 1", text)
        self.assertIn("**JSON Index:** 2", text)
        self.assertIn("**JSON ID:** N/A", text)
        self.assertIn("**JSON ID:** 0", text)
        self.assertNotIn("Orphan", text)
        self.assertNotIn("Answer one", self.body(slides[0]))
        self.assertIn("Answer one\n\n**Answer two**", self.body(slides[1]))
        self.assertNotIn("IGNORE_ME", self.body(slides[1]))

    def test_matching_ambiguity_does_not_advance_cursor(self):
        md = self.md_input("## Prompt:\n12/01/2026, 10:00:00 AM\nSame\n"
                           "## Prompt:\n12/01/2026, 10:01:00 AM\nLater\n")
        records = [message("user", "Same", "a", "2026-12-01T10:00:00"),
                   message("user", "Same", "b", "2026-12-01T10:00:00"),
                   message("user", "Later", "c", "2026-12-01T10:01:00")]
        path = self.json_input(records)
        proc = self.cli("--md", md, "--json", path)
        text, _ = self.read_map(md, 2)
        self.assertEqual(re.findall(r"(?m)^\*\*JSON ID:\*\* (.+?)\s*$", text), ["N/A", "c"])
        self.assertIn("Prompt 1, line 1: ambiguous match", proc.stderr)

    def test_matching_prefers_exact_to_partial(self):
        md = self.md_input("## Prompt:\n12/01/2026, 10:00:00 AM\nAlpha\n")
        path = self.json_input([message("user", "Alpha extended", "partial", "2026-12-01T10:00:00"),
                                message("user", "Alpha", "exact", "2026-12-01T10:00:00")])
        proc = self.cli("--md", md, "--json", path)
        text, _ = self.read_map(md, 1)
        self.assertIn("**JSON ID:** exact  ", text)
        self.assertNotIn("(*)", text)
        self.assertEqual(proc.stderr, "")

    def test_matching_partial_and_text_fallback(self):
        md = self.md_input("## Prompt:\n12/01/2026, 10:00:00 AM\nAlpha\n"
                           "## Prompt:\n12/01/2026, 10:01:00 AM\nBeta\n")
        path = self.json_input([message("user", "Alpha extended", "a", "2026-12-01T10:00:00"),
                                message("user", "Beta", "b", "2026-12-01T12:00:00")])
        proc = self.cli("--md", md, "--json", path)
        text, _ = self.read_map(md, 2)
        self.assertIn("**JSON ID:** a (*)", text)
        self.assertIn("**JSON ID:** b (*)", text)
        self.assertIn("timestamp + partial text", proc.stderr)
        self.assertIn("text match without matching timestamp", proc.stderr)
        self.assertEqual(text.count("ID association has a matching caveat"), 1)

    def test_approximate_matching(self):
        target = "The quick brown fox jumps over the lazy dog twice."
        md = self.md_input("## Prompt:\n12/01/2026, 10:00:00 AM\n" + target + "\n")
        path = self.json_input([message("user", target.replace("twice", "twixe"), "near")])
        proc = self.cli("--md", md, "--json", path)
        text, _ = self.read_map(md, 1)
        self.assertIn("**JSON ID:** near (*)", text)
        self.assertIn("approximate match", proc.stderr)

    def test_escaped_links_and_explicit_map(self):
        md = self.md_input(MD.read_text(encoding="utf-8"), "notes # (one).md")
        out = self.cwd / "nested directory" / "review.md"
        self.cli("--md", md, "-o", out)
        text, _ = self.read_map(md, 3, out)
        self.assertIn("%20%23%20%28one%29", text)

    def test_output_directory(self):
        out = self.cwd / "directory"
        self.cli("--json", JSON, "--output", out)
        self.read_map(JSON, 2, out / (JSON.stem + "-map.md"))

    def test_map_collision(self):
        out = self.cwd / (MD.stem + "-map.md")
        out.write_bytes(b"KEEP")
        proc = self.cli("--md", MD, code=1)
        self.assertIn("OUTPUT_COLLISION", proc.stderr)
        self.assertEqual(out.read_bytes(), b"KEEP")
        self.assertFalse((self.cwd / "slides").exists())

    def test_slides_collision(self):
        slides = self.cwd / "slides"
        slides.mkdir()
        keep = slides / "keep.txt"
        keep.write_bytes(b"KEEP")
        proc = self.cli("--md", MD, code=1)
        self.assertIn("OUTPUT_COLLISION", proc.stderr)
        self.assertEqual(keep.read_bytes(), b"KEEP")
        self.assertFalse((self.cwd / (MD.stem + "-map.md")).exists())

    def test_invalid_md_timestamp(self):
        path = self.md_input(MD.read_text(encoding="utf-8").replace("12/01/2026, 10:01:00 AM", "invalid"))
        proc = self.cli("--md", path, code=1)
        self.assertIn("Delimiter without timestamp: 19", proc.stderr)
        self.assertFalse((self.cwd / "slides").exists())

    def test_out_of_order_md_timestamp(self):
        path = self.md_input(MD.read_text(encoding="utf-8").replace("12/01/2026, 10:02:00 AM", "12/01/2026, 09:59:00 AM"))
        proc = self.cli("--md", path)
        text, slides = self.read_map(path, 2)
        self.assertIn("out-of-order timestamp", proc.stderr)
        self.assertIn("Gamma without response.", self.body(slides[1]))
        self.assertIn("**Lines:** 19\u201329", text)

    def test_physical_lines_with_unicode_separator(self):
        text = "## Prompt:\n12/01/2026, 10:00:00 AM\nA\u2028B\n## Prompt:\n12/01/2026, 10:01:00 AM\nC\n"
        path = self.cwd / "physical.md"
        path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
        self.cli("--md", path)
        index, slides = self.read_map(path, 2)
        self.assertIn("**Lines:** 1\u20133", index)
        self.assertIn("**Lines:** 4\u20136", index)
        self.assertIn("A\u2028B", self.body(slides[0]))

    def test_invalid_json_and_empty_conversation(self):
        for payload in ["{", '{"unexpected": []}', "[]"]:
            with self.subTest(payload=payload):
                path = self.cwd / "invalid.json"
                path.write_text(payload, encoding="utf-8")
                proc = self.cli("--json", path, code=1)
                self.assertIn("ERROR:", proc.stderr)
                self.assertFalse((self.cwd / "slides").exists())

    def test_help_and_required_input(self):
        proc = self.cli("--help")
        for flag in ("--md", "--json", "--output"):
            self.assertIn(flag, proc.stdout)
        proc = self.cli(code=2)
        self.assertIn("--md", proc.stderr)
        self.assertIn("--json", proc.stderr)


    def test_md_timestamps_after_blank_lines(self):
        # A real timestamp may follow one to three blank physical lines.
        lines = ["## Prompt:", "", "12/01/2026, 10:00:00 AM", "Alpha",
                 "## Response:", "", "  ", "", "12/01/2026, 10:00:01 AM", "Answer",
                 "## Prompt:", "", "", "", "12/01/2026, 10:01:00 AM", "Beta"]
        original = "\n".join(lines) + "\n"
        md = self.md_input(original)
        path = self.json_input([message("user", "Alpha", "u1", "2026-12-01T10:00:00"),
                                message("user", "Beta", "u2", "2026-12-01T10:01:00")])
        proc = self.cli("--md", md, "--json", path)
        index, slides = self.read_map(md, 2)
        self.assertIn("**Lines:** 1\u201310", index)
        self.assertIn("**Lines:** 11\u201316", index)
        self.assertIn('**User:** "Alpha"', index)
        self.assertIn('**Assistant:** "Answer"', index)
        self.assertIn("**JSON ID:** u1  ", index)
        self.assertIn("**JSON ID:** u2  ", index)
        self.assertNotIn("(*)", index)
        self.assertEqual(self.body(slides[0]), "\n".join(lines[:10]) + "\n")
        self.assertEqual(self.body(slides[1]), "\n".join(lines[10:]) + "\n")
        self.assertEqual(proc.stderr, "")

    def test_md_fenced_examples_do_not_create_turns(self):
        # Shorter fences, another fence character and trailing text cannot close
        # an open fence. Even a timestamped example is not a real delimiter.
        tick = chr(96)
        lines = ["## Prompt:", "12/01/2026, 10:00:00 AM", "Real question",
                 tick*4 + "md", "## Prompt:", "Example only",
                 tick*3, "## Response:", "Example response",
                 "~~~~", "## Prompt:", "12/01/2026, 10:00:02 AM", "Fake question",
                 tick*4 + "not a closing fence", "## Response:",
                 "12/01/2026, 10:00:03 AM", "Fake response", tick*5,
                 "## Response:", "12/01/2026, 10:00:04 AM", "Real answer",
                 "~~~md", "## Prompt:", "Example two", "## Response:", "Example answer",
                 "~~~~", "## Prompt:", "12/01/2026, 10:01:00 AM", "Next question"]
        md = self.md_input("\n".join(lines) + "\n")
        proc = self.cli("--md", md)
        index, slides = self.read_map(md, 2)
        self.assertIn("**Lines:** 1\u201327", index)
        self.assertIn("**Lines:** 28\u201330", index)
        self.assertIn('**User:** "Real question"', index)
        self.assertIn('**Assistant:** "Real answer', index)
        self.assertNotIn('**User:** "Fake question"', index)
        self.assertEqual(self.body(slides[0]), "\n".join(lines[:27]) + "\n")
        self.assertEqual(self.body(slides[1]), "\n".join(lines[27:]) + "\n")
        self.assertEqual(proc.stderr, "")

    def test_md_timestamp_gap_is_bounded(self):
        md = self.md_input("## Prompt:\n12/01/2026, 10:00:00 AM\nFirst\n"
                           "## Prompt:\n\n\n\n\n12/01/2026, 10:01:00 AM\nSecond\n")
        proc = self.cli("--md", md, code=1)
        self.assertIn("Delimiter without timestamp: 4", proc.stderr)
        self.assertFalse((self.cwd / "slides").exists())

    def test_md_unclosed_fence_is_reported(self):
        md = self.md_input("## Prompt:\n12/01/2026, 10:00:00 AM\nFirst\n"
                           "~~~md\n## Prompt:\n12/01/2026, 10:01:00 AM\nSecond\n")
        # Reject an unterminated fence before creating any outputs.
        proc = self.cli("--md", md, code=1)
        self.assertIn("fence", proc.stderr.lower())
        self.assertFalse((self.cwd / "slides").exists())
        self.assertFalse((self.cwd / (md.stem + "-map.md")).exists())


if __name__ == "__main__":
    unittest.main()
