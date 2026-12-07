"""Public regression tests using only synthetic conversation exports."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "test" / "fixtures"
FORMATS = ("speed-booster.json", "chatgpt-exporter.json", "ai-exporter.json")
RANKING = "orbit\t3\nsignal\t2\ndata\t2\ncafe\t1\n"
RATES = "orbit\t3\t3000.00/10k\nsignal\t2\t2000.00/10k\ndata\t2\t2000.00/10k\ncafe\t1\t1000.00/10k\n"


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cwd = Path(self.temp.name)
        self.env = os.environ.copy()
        self.env["PYTHONPATH"] = str(ROOT / "src")
        self.env["PYTHONIOENCODING"] = "utf-8"
        for key in ("REBORN_ROOT", "REBORN_CONFIG"):
            self.env.pop(key, None)

    def run_cli(self, *args, code=None):
        command = [sys.executable, str(ROOT / "src" / "frequencer2.py")] if code is None else [
            sys.executable, "-c", code
        ]
        return subprocess.run(
            [*command, *map(str, args)], cwd=self.cwd, env=self.env,
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )

    def assert_success(self, result, expected):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)

    def test_three_exporters_same_ranking(self):
        for name in FORMATS:
            with self.subTest(exporter=name):
                self.assert_success(self.run_cli(FIXTURES / name, "--print"), RATES)

    def test_no_rates(self):
        self.assert_success(self.run_cli(FIXTURES / FORMATS[0], "--print", "--no-rates"), RANKING)

    def test_rates_before_filters(self):
        self.assert_success(self.run_cli(FIXTURES / FORMATS[0], "--print", "--rates"), RATES)

    def test_stopwords_and_top(self):
        result = self.run_cli(
            FIXTURES / FORMATS[0], "--print", "--rates",
            "--stopwords", FIXTURES / "synthetic-stopwords.txt", "--top", 2,
        )
        self.assert_success(result, "signal\t2\t2000.00/10k\ndata\t2\t2000.00/10k\n")

    def test_no_stopwords_overrides_file(self):
        self.assert_success(self.run_cli(
            FIXTURES / FORMATS[0], "--print", "--stopwords",
            FIXTURES / "synthetic-stopwords.txt", "--no-stopwords",
        ), RATES)

    def test_minimum_length_and_tie_order(self):
        self.assert_success(self.run_cli(
            FIXTURES / FORMATS[0], "--print", "--no-rates", "--min-length", 5, "--top", 2,
        ), "orbit\t3\nsignal\t2\n")

    def test_arbitrary_relative_filename_and_additional_output(self):
        path = self.cwd / "conversation with spaces.json"
        path.write_bytes((FIXTURES / FORMATS[0]).read_bytes())
        output = self.cwd / "ranking.tsv"
        output.write_text("old contents", encoding="utf-8")
        self.assert_success(self.run_cli(path.name, "--print", "--output", output.name), RATES)
        self.assertEqual(output.read_text(encoding="utf-8"), RATES)

    def test_missing_corpus(self):
        result = self.run_cli("does-not-exist.json", "--print")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())

    def test_help_without_corpus(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for option in ("--stopwords", "--no-stopwords", "--rates", "--no-rates", "--md", "--output", "--print"):
            self.assertIn(option, result.stdout)

    def test_invalid_numeric_options(self):
        for option in ("--top", "--min-length"):
            with self.subTest(option=option):
                result = self.run_cli(FIXTURES / FORMATS[0], "--print", option, 0)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")

    def test_default_clipboard_and_additional_output(self):
        # Replace the clipboard backend inside the child process, never the OS clipboard.
        output = self.cwd / "ranking.tsv"
        code = "\n".join((
            "import sys",
            "from unittest.mock import patch",
            "from frequencer2 import main",
            "sys.argv = ['frequencer2', *sys.argv[1:]]",
            "with patch('pyperclip.copy') as copy:",
            "    status = main()",
            f"    copy.assert_called_once_with({RATES!r})",
            "    raise SystemExit(status)",
        ))
        self.assert_success(self.run_cli(FIXTURES / FORMATS[0], "--output", output, code=code), "")
        self.assertEqual(output.read_text(encoding="utf-8"), RATES)

    def assert_markdown(self, payload, corpus, expected_tsv):
        # Verify the semantic table contract, not decorative Markdown spacing.
        self.assertIn(str(corpus.resolve()), payload)
        rows = [line.strip().strip("|").split("|") for line in payload.splitlines()
                if line.strip().startswith("|") and line.strip().endswith("|")]
        cells = [[cell.strip() for cell in row] for row in rows]
        expected = [line.split("\t") for line in expected_tsv.splitlines()]
        self.assertGreaterEqual(len(cells), 2)
        columns = len(expected[0]) if expected else 3
        self.assertEqual(len(cells[0]), columns)
        self.assertEqual(len(cells[1]), columns)
        self.assertEqual(cells[2:], expected)

    def test_markdown_default_rates_and_additional_file(self):
        corpus = FIXTURES / FORMATS[0]
        output = self.cwd / "ranking.md"
        result = self.run_cli(corpus, "--print", "--md", "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_markdown(result.stdout, corpus, RATES)
        self.assertEqual(output.read_text(encoding="utf-8"), result.stdout)

    def test_markdown_no_rates_and_top(self):
        corpus = self.cwd / "conversation.json"
        corpus.write_bytes((FIXTURES / FORMATS[0]).read_bytes())
        result = self.run_cli(corpus.name, "--print", "--md", "--no-rates", "--top", 2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_markdown(result.stdout, corpus, "orbit\t3\nsignal\t2\n")

    def test_markdown_clipboard_matches_stdout_and_file(self):
        corpus = FIXTURES / FORMATS[0]
        result = self.run_cli(corpus, "--md", "--print")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_markdown(result.stdout, corpus, RATES)
        output = self.cwd / "ranking.md"
        code = "\n".join((
            "import sys",
            "from unittest.mock import patch",
            "from frequencer2 import main",
            "sys.argv = ['frequencer2', *sys.argv[1:]]",
            "with patch('pyperclip.copy') as copy:",
            "    status = main()",
            f"    copy.assert_called_once_with({result.stdout!r})",
            "    raise SystemExit(status)",
        ))
        self.assert_success(self.run_cli(corpus, "--md", "--output", output, code=code), "")
        self.assertEqual(output.read_text(encoding="utf-8"), result.stdout)


    def test_empty_markdown_preserves_columns(self):
        corpus = FIXTURES / FORMATS[0]
        for options, headers in (
            ((), ["Word", "Count", "Rate per 10k"]),
            (("--no-rates",), ["Word", "Count"]),
        ):
            with self.subTest(options=options):
                result = self.run_cli(corpus, "--print", "--md", "--min-length", 1000, *options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(str(corpus.resolve()), result.stdout)
                rows = [line.strip().strip("|").split("|")
                        for line in result.stdout.splitlines()
                        if line.strip().startswith("|")]
                self.assertEqual(len(rows), 2)
                self.assertEqual([cell.strip() for cell in rows[0]], headers)
                self.assertEqual(len(rows[1]), len(headers))

    def test_rates_last_option_wins(self):
        corpus = FIXTURES / FORMATS[0]
        for flags, expected in (
            (("--rates", "--no-rates"), RANKING),
            (("--no-rates", "--rates"), RATES),
        ):
            with self.subTest(flags=flags):
                self.assert_success(self.run_cli(corpus, "--print", *flags), expected)

    def test_markdown_path_with_backticks(self):
        corpus = self.cwd / "conversation `` sample.json"
        corpus.write_bytes((FIXTURES / FORMATS[0]).read_bytes())
        result = self.run_cli(corpus.name, "--print", "--md", "--no-rates")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_markdown(result.stdout, corpus, RANKING)
        # A code span must use a delimiter longer than the path's backtick run.
        header = next(line for line in result.stdout.splitlines() if line.startswith("**CORPUS:**"))
        self.assertEqual(header, f"**CORPUS:** ``` {corpus.resolve()} ```")


    def assert_output_collision(self, result, path, original):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("--output must not overwrite an input file", result.stderr)
        self.assertEqual(path.read_bytes(), original)

    def test_output_cannot_overwrite_corpus(self):
        corpus = self.cwd / "conversation.json"
        original = (FIXTURES / FORMATS[0]).read_bytes()
        corpus.write_bytes(original)
        result = self.run_cli(corpus.name, "--print", "--output", corpus.resolve())
        self.assert_output_collision(result, corpus, original)

    def test_output_cannot_overwrite_active_stopwords(self):
        corpus = self.cwd / "conversation.json"
        original_corpus = (FIXTURES / FORMATS[0]).read_bytes()
        corpus.write_bytes(original_corpus)
        stopwords = self.cwd / "my-stopwords.txt"
        original = b"orbit\n"
        stopwords.write_bytes(original)
        result = self.run_cli(corpus, "--print", "--stopwords", stopwords.name,
                              "--output", stopwords.resolve())
        self.assert_output_collision(result, stopwords, original)
        self.assertEqual(corpus.read_bytes(), original_corpus)

    def test_output_cannot_overwrite_corpus_hardlink(self):
        corpus = self.cwd / "conversation.json"
        original = (FIXTURES / FORMATS[0]).read_bytes()
        corpus.write_bytes(original)
        alias = self.cwd / "ranking.tsv"
        try:
            os.link(corpus, alias)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        result = self.run_cli(corpus, "--print", "--output", alias)
        self.assert_output_collision(result, corpus, original)
        self.assertEqual(alias.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
