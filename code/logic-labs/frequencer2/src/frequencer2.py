#!/usr/bin/env python3
# Copyright 2025-present Alexandre Gomiero de Oliveira
# SPDX-License-Identifier: Apache-2.0

"""Rank words in assistant responses from exported JSON conversations.

Rates per 10,000 lexical tokens are enabled by default; --no-rates omits them.
Output is TSV unless --md requests a Markdown table with corpus provenance.
The same ranking is sent to the clipboard or stdout and, optionally, a file.
"""

from __future__ import annotations

import argparse
import re
import sys
import json
from collections import Counter as FrequencyCounter
from pathlib import Path
import pandas as pd
from words import sanitize  # Keep text normalization independent of corpus loading.


# No default corpus path: callers must supply a file explicitly.
# A private configuration could supply a path such as Path("corpora/conversation.json").
DEFAULT_CORPUS: Path | None = None
# No default stopword file. A caller may supply Path("stopwords.txt"),
# a UTF-8 file containing one word per line, via --stopwords.
DEFAULT_STOPWORDS: Path | None = None


class WordCounterSimple:
    """Count normalized words independently of Markdown parsing and corpus loading."""

    @staticmethod
    def count(words: list[str], stopwords: set[str], min_length: int) -> FrequencyCounter[str]:
        """Return word counts after applying the minimum length and stopword filters."""
        # main() computes the total token count before filtering to keep rates comparable.
        return FrequencyCounter(
            word for word in words
            if len(word) >= min_length and word not in stopwords
        )



class Loader:
    """Base contract for converting a decoded JSON corpus into a DataFrame."""

    def load(self, corpus) -> pd.DataFrame:
        """Convert decoded JSON using the schema of the corresponding exporter."""
        raise NotImplementedError("This loader must implement load().")


class SpeedBoosterLoader(Loader):
    """Load conversations exported by Speed Booster."""

    def load(self, corpus: dict) -> pd.DataFrame:
        """Return messages with the existing role and content fields."""
        # Standardize the timestamp column while retaining the other metadata.
        return pd.DataFrame(corpus["messages"]).rename(
            columns={"create_time": "created_at"}
        )


class ChatGPTLoader(Loader):
    """Load conversations exported by ChatGPT Exporter."""

    def load(self, corpus: dict) -> pd.DataFrame:
        """Map exporter-specific fields and roles to the shared message schema."""
        # Map content and timestamp fields to the common column names.
        df = pd.DataFrame(corpus["messages"]).rename(
            columns={"say": "content", "time": "created_at"}
        )
        # Normalize role names without changing message order.
        df["role"] = df["role"].replace({
            "Prompt": "user",
            "Response": "assistant",
        })
        return df


class AIExporterLoader(Loader):
    """Load conversations exported by AI Exporter."""

    def load(self, corpus: list) -> pd.DataFrame:
        """Extract text from content blocks while retaining other message metadata."""
        # AI Exporter stores the message list directly at the JSON root.
        df = pd.DataFrame(corpus)

        # Join string-valued text blocks in their original order; ignore other block types.
        df["content"] = df["contents"].apply(
            lambda blocks: "\n".join(
                block["content"]
                for block in blocks
                if block.get("type") == "text"
                and isinstance(block.get("content"), str)
            )
        )

        # Prefer modelId because model may identify only a generic model family.
        if "modelId" in df.columns:
            df["model"] = df["modelId"]

        return df


def read_stopwords(path: Path) -> set[str]:
    """Read case-folded stopwords from a UTF-8 file, ignoring blank lines and comments."""
    return {
        line.strip().casefold()
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

def format_ranking(
    counts: FrequencyCounter[str], total_tokens: int, top: int, rates: bool
) -> str:
    """Return the legacy tab-separated ranking, optionally including rates per 10,000 tokens."""
    lines = []

    # Keep the top-ranked rows and use the same rate precision for every output format.
    for word, count in counts.most_common(top):
        if rates:
            rate = 10_000 * count / total_tokens if total_tokens else 0
            lines.append(f"{word}\t{count}\t{rate:.2f}/10k")
        else:
            lines.append(f"{word}\t{count}")

    # Preserve the trailing newline of the V1 format for nonempty rankings.
    return "\n".join(lines) + ("\n" if lines else "")


def format_md(ranking: str, corpus_path: Path, rates: bool) -> str:
    """Render the existing TSV ranking as Markdown without recounting words."""
    path_text = str(corpus_path.resolve())
    # Use a code-span delimiter longer than any backtick run in the path.
    delimiter = "`" * (1 + max((len(run) for run in re.findall(r"`+", path_text)), default=0))
    headers = ["Word", "Count"]
    alignment = [":---", "---:"]
    if rates:
        headers.append("Rate per 10k")
        alignment.append("---:")

    def row(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    # The explicit rates flag also defines the columns when no words survive.
    lines = [
        f"**CORPUS:** {delimiter} {path_text} {delimiter}",
        "",
        row(headers),
        row(alignment),
    ]
    lines.extend(row(line.split("\t")) for line in ranking.splitlines())
    return "\n".join(lines) + "\n"


def emit_ranking(
    ranking: str, print_stdout: bool, *, corpus_path: Path,
    rates: bool, markdown: bool, output: Path | None
) -> None:
    """Format once, then deliver the same payload to every selected destination."""
    if markdown:
        ranking = format_md(ranking, corpus_path, rates)
    # Save the additional file first, retaining the existing delivery order.
    if output is not None:
        output.write_text(ranking, encoding="utf-8", newline="")
    if print_stdout:
        # Keep stdout free of diagnostics so the ranking can be piped or redirected.
        print(ranking, end="")
    else:
        # Import the clipboard dependency only when clipboard output is requested.
        import pyperclip
        pyperclip.copy(ranking)


def build_parser() -> argparse.ArgumentParser:
    """Define the CLI contract and its complete command-line help."""
    parser = argparse.ArgumentParser(
        prog="frequencer2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""DESCRIPTION
    Count lexical word frequencies in assistant responses from a JSON
    conversation export. User prompts are excluded. Markdown is rendered
    before tokenization; words are case-folded and converted to ASCII.""",
        epilog="""INPUT FORMATS
    Speed Booster, ChatGPT Exporter and AI Exporter JSON exports.
    The format is detected from JSON structure, not the filename.
    CORPUS may be an absolute path or a path relative to the working directory.
    Stopword files contain one word per line (UTF-8); blank lines and
    lines starting with # are ignored. No stopwords are applied by default.

OUTPUT
    Tab-separated rows: word, count, and rate per 10,000 lexical tokens
    (not language-model tokens). Rates are enabled by default; --no-rates
    removes the rate column. Rates use the token count before filtering,
    including tokens that become empty during normalization.
    Equal counts retain first-occurrence order. Use --md for a Markdown
    table with the absolute corpus path; review that path before sharing.
    The default destination is the clipboard; --print selects stdout.
    Diagnostics go to stderr. --output FILE also saves the selected format
    as UTF-8 and overwrites an existing file, but never an active input.

EXAMPLES
    python src/frequencer2.py conversation.json
    python src/frequencer2.py "exports/my conversation.json" --print
    python src/frequencer2.py conversation.json --top 20 --print
    python src/frequencer2.py conversation.json --no-rates --print
    python src/frequencer2.py conversation.json --md --output ranking.md --print
    python src/frequencer2.py conversation.json --stopwords my-stopwords.txt --print
    python src/frequencer2.py conversation.json --output ranking.tsv --print

EXIT STATUS
    0  Success (including --help).
    1  Corpus reading, processing or output error.
    2  Invalid command-line arguments.""",
    )
    parser.add_argument("corpus", metavar="CORPUS", type=Path,
                        help="Path to a JSON conversation export (required).")
    parser.add_argument("--stopwords", metavar="FILE", type=Path,
                        default=DEFAULT_STOPWORDS, help="UTF-8 stopword file; one word per line.")
    parser.add_argument("--no-stopwords", action="store_true",
                        help="Disable stopword filtering, even when --stopwords is supplied.")
    parser.add_argument("--top", type=int, default=100,
                        help="Maximum number of ranked words (default: 100).")
    parser.add_argument("--min-length", type=int, default=4,
                        help="Minimum normalized word length (default: 4).")
    parser.add_argument("--rates", action=argparse.BooleanOptionalAction, default=True,
                        help="Include rates per 10,000 lexical tokens (default: enabled); use --no-rates to omit them.")
    parser.add_argument("--md", action="store_true",
                        help="Output a Markdown table with the absolute corpus path instead of TSV.")
    parser.add_argument("--print", action="store_true",
                        help="Write the ranking to stdout instead of the clipboard.")
    parser.add_argument("--output", metavar="FILE", type=Path,
                        help="Also write the ranking to FILE (UTF-8); overwrite if it exists, except active inputs.")
    return parser


def get_args() -> tuple[argparse.Namespace, Path]:
    """Validate arguments without inferring filenames or private paths."""
    parser = build_parser()
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be greater than zero")
    if args.min_length < 1:
        parser.error("--min-length must be greater than zero")
    if not args.corpus.is_file():
        parser.error(f"Corpus not found or not a file: {args.corpus}")
    # Reject output aliases of active inputs before reading or writing any data.
    if args.output is not None:
        inputs = [args.corpus]
        if args.stopwords is not None and not args.no_stopwords:
            inputs.append(args.stopwords)
        try:
            for input_path in inputs:
                if args.output.resolve() == input_path.resolve() or (
                    args.output.exists() and input_path.exists()
                    and args.output.samefile(input_path)
                ):
                    parser.error(f"--output must not overwrite an input file: {input_path}")
        except (OSError, RuntimeError) as exc:
            parser.error(f"Cannot validate output path: {exc}")
    return args, args.corpus


def load_corpus(corpus_path: Path) -> pd.DataFrame:
    """Read JSON and choose the appropriate loader from its structure."""
    with corpus_path.open("r", encoding="utf-8") as source:
        corpus_json = json.load(source)

    # Select by schema rather than by exporter-specific filename conventions.
    if isinstance(corpus_json, list):
        loader = AIExporterLoader()
    elif isinstance(corpus_json, dict) and "metadata" in corpus_json:
        loader = ChatGPTLoader()
    elif isinstance(corpus_json, dict) and "exported_at" in corpus_json:
        loader = SpeedBoosterLoader()
    else:
        raise ValueError("No loader is available for this corpus format.")

    return loader.load(corpus_json)


def main() -> int:
    """Coordinate corpus loading, word counting, ranking formatting and output."""
    args, corpus_path = get_args()
    try:
        corpus_df = load_corpus(corpus_path)
        # Analyze assistant responses only, keeping the source message order.
        assistant_texts = corpus_df.loc[
            corpus_df["role"] == "assistant", "content"
        ].to_numpy()
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"Error reading corpus: {exc}", file=sys.stderr)
        return 1

    # Normalize selected responses without modifying the original DataFrame.
    words = sanitize(assistant_texts)

    try:
        # Use the unfiltered lexical token count as the denominator for normalized rates.
        total_tokens = len(words)
        stopwords = (
            read_stopwords(args.stopwords)
            if args.stopwords is not None and not args.no_stopwords
            else set()
        )

        # Counting and formatting are independent of the exporter schema.
        counts = WordCounterSimple.count(words, stopwords, args.min_length)
        ranking = format_ranking(counts, total_tokens, args.top, args.rates)

    except (OSError, UnicodeError) as exc:
        print(f"Error reading stopwords: {exc}", file=sys.stderr)
        return 1

    try:
        # Select the output format once; the file and primary destination agree.
        emit_ranking(
            ranking, args.print, corpus_path=corpus_path,
            rates=args.rates, markdown=args.md, output=args.output,
        )
    except Exception as exc:
        # Report output delivery failures separately from counting and formatting.
        print(f"Error delivering ranking: {exc}", file=sys.stderr)
        return 1

    # Send diagnostics to stderr so stdout contains only ranking data.
    if not args.print:
        print(f"Ranking copied to the clipboard ({min(len(counts), args.top)} words).", file=sys.stderr)
    print(f"Total lexical tokens (before filtering): {total_tokens}", file=sys.stderr)
    print(f"Distinct words after filtering: {len(counts)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
