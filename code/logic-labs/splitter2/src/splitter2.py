#!/usr/bin/env python3
# Copyright 2025-present Alexandre Gomiero de Oliveira
# SPDX-License-Identifier: Apache-2.0

"""Split exported conversations into navigable Markdown slides and a corpus map.

Examples:
    python src/splitter2.py --md conversation.md
    python src/splitter2.py --json conversation.json
    python src/splitter2.py --md conversation.md --json conversation.json -o review.md

With both inputs, Markdown determines the content and source lines;
JSON supplies message IDs through chronological, heuristic matching.
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from io import StringIO
from pathlib import Path
from urllib.parse import quote

VERSION = "4.0"
PROMPT_RE = re.compile(r"^## Prompt\s*:", re.I)
RESPONSE_RE = re.compile(r"^## Response\s*:", re.I)
TIME_RE = re.compile(r"^(\d{1,2}/\d{1,2}/\d{4}),?\s+(\d{1,2}:\d{2}:\d{2}\s*[AP]M)", re.I)


@dataclass
class Turn:
    """One user prompt, its response, and its original source location."""
    position: int
    prompt: str
    response: str = ""
    time: datetime | None = None
    last_line: int | None = None
    section: str = ""
    json_id: str = ""
    match_note: str = ""


def parse_time(value):
    """Read supported export timestamps without inventing missing dates."""
    if not isinstance(value, str) or not value:
        return None
    m = TIME_RE.match(value.strip())
    if m:
        try:
            return datetime.strptime(m.group(1) + " " + m.group(2).upper().replace(" ", ""), "%m/%d/%Y %I:%M:%S%p")
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value[:19], fmt)
        except ValueError:
            pass
    return None


def norm(text):
    """Normalize whitespace for comparison without changing slide content."""
    return re.sub(r"\s+", " ", text).strip()


def first_speech(text, limit):
    """Keep previews short without including structural separators."""
    selected = []
    for line in text.splitlines():
        value = line.strip()
        if not value or value in ("---", "***") or TIME_RE.match(value):
            continue
        selected.append(norm(value).replace('"', "'"))
        if len(selected) == limit:
            break
    return " ".join(selected)


def stamp_after(lines, index):
    """Find a timestamp after at most three blank physical lines."""
    for i in range(index + 1, min(index + 5, len(lines))):
        value = lines[i].strip()
        if value:
            return i, parse_time(value)
    return None, None


def markdown_delimiters(lines):
    """Find prompt/response markers outside fenced code examples."""
    markers = set()
    fence = None
    for i, line in enumerate(lines):
        m = re.match(r"^\s*([\x60]{3,}|~{3,})(.*)$", line.rstrip("\n"))
        if fence:
            char, length, opened = fence
            # Only the same character, sufficient length and no trailing
            # content can close a fence. Nested examples remain literal.
            if m and m[1][0] == char and len(m[1]) >= length and not m[2].strip():
                fence = None
            continue
        if m:
            fence = (m[1][0], len(m[1]), i + 1)
        elif PROMPT_RE.match(line) or RESPONSE_RE.match(line):
            markers.add(i)
    if fence:
        # Do not silently hide possible turns after an unterminated example.
        raise ValueError(f"Unclosed code fence at line {fence[2]}.")
    return markers


def main_turns(lines, markers):
    """Validate chronological prompt delimiters outside code examples."""
    starts, rejected = [], []
    last = None
    for i in sorted(markers):
        if not PROMPT_RE.match(lines[i]):
            continue
        stamp_index, dt = stamp_after(lines, i)
        if dt is None:
            rejected.append((i + 1, "missing/invalid timestamp"))
        elif last is not None and dt < last:
            rejected.append((i + 1, "out-of-order timestamp"))
        else:
            starts.append((i, stamp_index, dt))
            last = dt
    if not starts:
        raise ValueError("No main prompt with a valid timestamp.")
    invalid = [str(n) for n, reason in rejected if reason == "missing/invalid timestamp"]
    if invalid:
        raise ValueError("Delimiter without timestamp: " + ", ".join(invalid))
    for line, reason in rejected:
        print(f"Warning: line {line}: {reason}", file=sys.stderr)
    return starts


def read_markdown(path):
    """Extract turns and retain each original Markdown section."""
    # Universal newlines normalize CRLF/CR; StringIO counts physical lines,
    # not embedded Unicode separators such as U+2028.
    lines = StringIO(path.read_text(encoding="utf-8-sig")).readlines()
    markers = markdown_delimiters(lines)
    starts = main_turns(lines, markers)
    turns = []
    for num, (start, stamp_index, pt) in enumerate(starts, 1):
        # The next start is exclusive as an index, but equals the inclusive
        # last physical line number of this turn (one-based).
        end = starts[num][0] if num < len(starts) else len(lines)
        response_at = response_stamp = None
        for i in range(stamp_index + 1, end):
            if i in markers and RESPONSE_RE.match(lines[i]):
                j, dt = stamp_after(lines, i)
                if dt and dt >= pt and j < end:
                    response_at, response_stamp = i, j
                    break
        # Slice after the actual timestamp, not a fixed offset. The complete
        # original section (including blank lines and examples) stays intact.
        prompt = "".join(lines[stamp_index + 1:response_at if response_at is not None else end])
        response = "".join(lines[response_stamp + 1:end]) if response_stamp is not None else ""
        turns.append(Turn(start + 1, prompt, response, pt, end, "".join(lines[start:end])))
    return turns


def message_text(item):
    """Preserve text/Markdown blocks; ignore non-text attachments."""
    contents = item.get("contents", [])
    if not isinstance(contents, list):
        raise ValueError("Invalid JSON message contents.")
    return "\n".join(c["content"] for c in contents
                     if isinstance(c, dict) and c.get("type") in ("text", "markdown")
                     and isinstance(c.get("content"), str))


def read_json(path):
    """Extract turns from an AI Exporter message list in its original order."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, dict):
        data = data.get("messages", data.get("data"))
    if not isinstance(data, list):
        raise ValueError("Expected an AI Exporter message list.")
    turns = []
    # Each user message opens a turn; later assistant messages belong to it
    # until the next user message. Keep the original message index.
    for index, item in enumerate(data):
        if not isinstance(item, dict) or "role" not in item:
            raise ValueError(f"Invalid JSON message at index {index}.")
        role = item["role"]
        if role == "user":
            pid = item.get("id")
            turns.append(Turn(index, message_text(item),
                              time=parse_time(item.get("created_at")),
                              json_id=str(pid) if pid is not None else ""))
        elif role == "assistant" and turns:
            response = message_text(item)
            if response:
                turns[-1].response = "\n\n".join(filter(None, (turns[-1].response, response)))
    return turns


def match_id(turn, records, cursor):
    """Prefer chronological timestamp/content matches; never break ties arbitrarily."""
    # Search only records at or beyond the cursor: earlier matches are consumed.
    target = norm(turn.prompt)
    candidates = [(i, r, norm(r.prompt)) for i, r in enumerate(records[cursor:], cursor)]
    timed = [(i, r, t) for i, r, t in candidates if turn.time and r.time == turn.time]

    # Advance the cursor only for a unique candidate, never for an ambiguity.
    def pick(matches, note):
        if len(matches) == 1:
            i, r, _ = matches[0]
            return r.json_id, i + 1, note if r.json_id else "missing JSON ID"
        return "", cursor, "ambiguous match"

    # Priority 1: matching timestamp, then exact normalized text before substring.
    exact = [(i, r, t) for i, r, t in timed if target and target == t]
    if exact:
        return pick(exact, "")
    partial = [(i, r, t) for i, r, t in timed if target and t and (target in t or t in target)]
    if partial:
        return pick(partial, "timestamp + partial text")
    # Priority 2: a unique timestamp can link divergent text, with a caveat.
    if timed:
        return pick(timed, "text mismatch")
    # Priority 3: without a matching timestamp, try exact text, then similarity.
    # Both fallbacks carry a caveat; tied best scores remain ambiguous.
    exact = [(i, r, t) for i, r, t in candidates if target and target == t]
    if exact:
        return pick(exact, "text match without matching timestamp")
    scored = [(SequenceMatcher(None, target, t).ratio(), (i, r, t))
              for i, r, t in candidates if target and t]
    if scored:
        best = max(score for score, _ in scored)
        if best >= 0.96:
            return pick([entry for score, entry in scored if score == best], "approximate match")
    return "", cursor, "no match"


def associate_ids(turns, records):
    """Associate JSON IDs without modifying the Markdown source sections."""
    cursor = 0
    for turn in turns:
        turn.json_id, cursor, turn.match_note = match_id(turn, records, cursor)


def output_paths(source, output):
    """Resolve the map and slide directory, refusing existing outputs."""
    base = output or Path.cwd()
    map_path = base if base.suffix.lower() == ".md" else base / f"{source.stem}-map.md"
    slides = map_path.parent / "slides"
    for path in (map_path, slides):
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"OUTPUT_COLLISION: {path}")
    return map_path, slides


def id_label(turn):
    # The map is a navigation interface, not a matching report.
    return (turn.json_id + (" (*)" if turn.match_note else "")) if turn.json_id else "N/A"


def write_slides(turns, slides, md_path, json_path, generated):
    """Write one Markdown slide per turn with its source locator."""
    source = md_path or json_path
    filenames = []
    for num, turn in enumerate(turns, 1):
        locator = f"ln{turn.position}" if md_path else f"idx{turn.position}"
        filename = f"{source.stem}-slide-s{num}-{locator}.md"
        header = [f"**SLIDER-VERSION:** {VERSION}", f"**SLIDE:** {num}", f"**DATE:** {generated}"]
        if md_path:
            header.extend([f"**CORPUS:** {md_path}", f"**LINE:** {turn.position}"])
        if json_path:
            header.append(f"**JSON:** {json_path}")
            if not md_path:
                header.append(f"**JSON INDEX:** {turn.position}")
            header.append(f"**JSON ID:** {id_label(turn)}")
        body = turn.section if md_path else f"## Prompt:\n\n{turn.prompt}\n\n## Response:\n\n{turn.response}\n"
        (slides / filename).write_text("\n".join(header) + "\n" + "-" * 79 + "\n\n" + body, encoding="utf-8")
        filenames.append(filename)
    return filenames


def write_map(turns, filenames, map_path, md_path, json_path, generated):
    """Build a concise navigation map with relative links and short previews."""
    source = md_path or json_path
    out = [f"# Corpus map: {source.stem}\n\n"]
    if md_path:
        out.append(f"**Corpus:** {md_path}  \n")
    if json_path:
        out.append(f"**JSON:** {json_path}  \n")
    out.append(f"**Total prompts:** {len(turns)}  \n**Generated at:** {generated}\n\n")
    if any(turn.json_id and turn.match_note for turn in turns):
        out.append("(*) ID association has a matching caveat; see diagnostics.\n\n")
    for num, (turn, filename) in enumerate(zip(turns, filenames), 1):
        out.append(f"---\n\n## Prompt {num}\n\n")
        if md_path:
            out.append(f"**Lines:** {turn.position}\u2013{turn.last_line}  \n")
        else:
            out.append(f"**JSON Index:** {turn.position}  \n")
        if json_path:
            out.append(f"**JSON ID:** {id_label(turn)}  \n")
        out.append(f"**Link:** [Slide {num}]({quote('slides/' + filename)})  \n")
        out.append(f'**User:** "{first_speech(turn.prompt, 1)}"  \n')
        out.append(f'**Assistant:** "{first_speech(turn.response, 3)}"\n\n')
    map_path.write_text("".join(out), encoding="utf-8")


def build_parser():
    """Build the command-line interface and its man-style help."""
    parser = argparse.ArgumentParser(
        prog="splitter2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""DESCRIPTION
    Generate Markdown slides and a navigable corpus map.
    Use --md, --json, or both. When both are supplied, Markdown determines
    the content and source lines; JSON supplies IDs through matching.""",
        epilog="""INPUT FORMATS
    Markdown: exported conversations with ## Prompt: / ## Response:
              delimiters followed by supported timestamps (up to three blank
              lines allowed). Fenced code examples are ignored as delimiters.
    JSON: AI Exporter message list (or messages/data wrapper), with role
          and text/markdown content blocks. JSON indexes are zero-based.

OUTPUT
    One map and a slides/ directory beside it. By default, both are
    created in the current directory. Existing outputs are not overwritten.
    Headers contain absolute source paths; review before sharing.
    Matching caveats are marked (*) beside IDs and explained on stderr.

EXAMPLES
    python src/splitter2.py --md conversation.md
    python src/splitter2.py --json conversation.json
    python src/splitter2.py --md conversation.md --json conversation.json -o review.md

EXIT STATUS
    0  Success (including matching caveats).
    1  Input or output processing error.
    2  Invalid command-line arguments.""")
    parser.add_argument("--md", type=Path, help="Markdown corpus with Prompt/Response delimiters and timestamps")
    parser.add_argument("--json", type=Path, help="AI Exporter JSON message list")
    parser.add_argument("-o", "--output", type=Path, help="Output map (.md) or directory (default: current directory)")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.md is None and args.json is None:
        parser.error("at least one of --md or --json is required")
    try:
        md_path = args.md.expanduser().resolve() if args.md else None
        json_path = args.json.expanduser().resolve() if args.json else None
        output = args.output.expanduser().resolve() if args.output else None
        # Markdown is the authority for content and position in combined mode.
        turns = read_markdown(md_path) if md_path else read_json(json_path)
        if md_path and json_path:
            associate_ids(turns, read_json(json_path))
        if not turns:
            raise ValueError("No user prompts found.")
        map_path, slides = output_paths(md_path or json_path, output)
        slides.mkdir(parents=True)
        generated = datetime.now().isoformat(timespec="seconds")
        filenames = write_slides(turns, slides, md_path, json_path, generated)
        write_map(turns, filenames, map_path, md_path, json_path, generated)
        print(f"Map created: {map_path}")
        print(f"Slides generated: {len(turns)}")
        if md_path and json_path:
            print(f"Matched IDs: {sum(bool(t.json_id) for t in turns)}/{len(turns)}")
            issues = [(n, t) for n, t in enumerate(turns, 1) if t.match_note]
            if issues:
                print(f"Matching caveats: {len(issues)}", file=sys.stderr)
                for n, turn in issues:
                    print(f"  Prompt {n}, line {turn.position}: {turn.match_note}", file=sys.stderr)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
