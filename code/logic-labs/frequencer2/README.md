# Frequencer2

A command-line tool for lexical frequency analysis of exported AI chat conversations.

Frequencer2 counts words in assistant responses, excluding user prompts. It helps researchers, developers, and curious users identify recurring vocabulary, compare conversations of different lengths, and investigate changes in an assistant's language over time.

The tool works locally with JSON files. It does not require an AI API, an API key, or a Reborn configuration.

## Getting started

Download or clone this repository, open a terminal in its root directory, and install the Python dependencies:

```sh
python -m pip install pandas mistune beautifulsoup4 pyperclip
```

Python 3.10 or later is declared in the project metadata. Direct script execution has been tested on Python 3.15.

No installation of Frequencer2 itself is required:

```sh
python src/frequencer2.py --help
python src/frequencer2.py conversation.json --print
```

Replace `conversation.json` with the path to your exported conversation. Absolute paths and paths relative to the current working directory are accepted. Quote paths containing spaces.

## Supported input formats

| Exporter | JSON structure |
| --- | --- |
| Speed Booster | Object with `exported_at` and `messages` |
| ChatGPT Exporter | Object with `metadata` and `messages` |
| AI Exporter | Array of messages containing content blocks |

The loader is selected from the JSON structure, not the filename. For AI Exporter, only string-valued text blocks are analyzed; attachments and other block types are ignored. The exported messages must follow the corresponding supported schema.

## A reproducible use case

Suppose you want to identify repeated vocabulary in an assistant's responses without counting the user's prompts. The repository includes three synthetic exports representing the same conversation. Use the Speed Booster fixture to try the following commands:

```sh
python src/frequencer2.py test/fixtures/speed-booster.json --print
```

Output (tab-separated, without a header):

```text
orbit	3	3000.00/10k
signal	2	2000.00/10k
data	2	2000.00/10k
cafe	1	1000.00/10k
```

The columns are the normalized word, its occurrence count, and its rate per 10,000 lexical tokens. In this fixture, the denominator is 10 tokens before filtering, so three occurrences of "orbit" produce a rate of 3000.00/10k.

To compare conversations of different lengths, compare normalized rates rather than raw counts alone. These rates describe lexical frequency; they are not a measure of semantic similarity or language-model token usage.

### Counts only

```sh
python src/frequencer2.py test/fixtures/speed-booster.json --no-rates --print
```

```text
orbit	3
signal	2
data	2
cafe	1
```

### Filter common words and limit the ranking

```sh
python src/frequencer2.py test/fixtures/speed-booster.json --stopwords test/fixtures/synthetic-stopwords.txt --top 2 --print
```

```text
signal	2	2000.00/10k
data	2	2000.00/10k
```

The synthetic stopword list excludes "orbit". The denominator stays the same because rates are calculated before filtering.

### Generate a Markdown report

```sh
python src/frequencer2.py test/fixtures/speed-booster.json --md --print --output ranking.md
```

Example Markdown output, with an illustrative absolute path substituted for the local path:

**CORPUS:** ` /example/frequencer2/test/fixtures/speed-booster.json `

| Word | Count | Rate per 10k |
| :--- | ---: | ---: |
| orbit | 3 | 3000.00/10k |
| signal | 2 | 2000.00/10k |
| data | 2 | 2000.00/10k |
| cafe | 1 | 1000.00/10k |

The same report is written to stdout and to `ranking.md`. Review the absolute corpus path before sharing Markdown reports: it may reveal personal directory names.

## Command-line options

| Argument | Description |
| --- | --- |
| `CORPUS` | Required path to a JSON conversation export. |
| `-h`, `--help` | Show detailed help. |
| `--stopwords FILE` | Apply a UTF-8 stopword list. None by default. |
| `--no-stopwords` | Disable stopword filtering even if a file is specified. |
| `--top TOP` | Maximum ranked words; default 100. |
| `--min-length MIN_LENGTH` | Minimum normalized word length; default 4. |
| `--rates` | Include rates per 10,000 lexical tokens; enabled by default. |
| `--no-rates` | Omit the rate column. The last rate option wins if both are supplied. |
| `--md` | Output a Markdown table instead of TSV. |
| `--print` | Send the ranking to stdout instead of the clipboard. |
| `--output FILE` | Also save the selected output format as UTF-8, overwriting an existing file. |

Without `--print`, the result goes to the system clipboard, making it convenient to paste into a spreadsheet or editor. Clipboard support depends on the operating system; use `--print` in headless environments or pipelines. Diagnostics go to stderr.

Output format is selected by `--md`, not by the filename extension. `--output` adds a file destination; it does not replace stdout or the clipboard. **Never use the corpus or stopword file as the output path.**

## Stopword files

Supply a UTF-8 text file with one word per line. Empty lines and lines beginning with `#` are ignored. Entries are case-folded, but accents are not removed from the stopword list; provide words in their normalized ASCII form (for example, `cafe`).

The repository includes an empty `src/stopwords.txt` template. No stopword file is loaded automatically. Keep your personal list outside the tracked template and pass its path explicitly with `--stopwords`.

## How counting works

1. Load the JSON and select assistant responses in message order.
2. Render Markdown and extract text rather than counting HTML tags or link attributes.
3. Extract Unicode word tokens, excluding decimal digits and underscores.
4. Apply case folding, NFD normalization, and ASCII encoding with non-ASCII characters ignored.
5. Count words that satisfy the minimum length and stopword filters.
6. Rank by descending occurrence count; ties preserve first occurrence.

The normalized rate is calculated as:

```text
rate = 10000 * word_count / total_lexical_tokens_before_filtering
```

Rates use the full pre-filter token count, including tokens that become empty during ASCII normalization. This makes the denominator independent of the stopword and minimum-length settings. Rates are displayed with two decimal places.

### Limitations

- The current normalization removes accents and discards non-ASCII characters that cannot be represented in ASCII. It is not suitable for faithful analysis of all languages or writing systems.
- The tool counts lexical words, not LLM tokenizer tokens, phrases, concepts, or sentiment.
- Only the supported conversation export schemas and assistant responses are analyzed.
- Large exports are loaded into memory. No comparative performance benchmark is claimed.

## Tests

From the repository root, with dependencies installed:

```sh
python -m unittest discover -s test -v
```

The test suite uses synthetic conversation exports and mocks clipboard access. It does not require private conversation data or a personal stopword list.

## Project structure

```text
src/
  frequencer2.py
  words.py
  stopwords.txt
test/
  test_cli.py
  fixtures/
pyproject.toml
README.md
LICENSE
NOTICE
```

The project metadata also defines an optional command-line entry point. The direct script workflow above is the validated usage path for this release.

## License and origin

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.

Frequencer2 was developed as part of [Reborn♾️](https://github.com/gomiero/reborn), an experimental research project exploring human-agent collaboration and software engineering.
