# Copyright 2025-present Alexandre Gomiero de Oliveira
# SPDX-License-Identifier: Apache-2.0

"""Text normalization for Frequencer word counting."""

import unicodedata
import re
from collections.abc import Iterable

import mistune
from bs4 import BeautifulSoup


# Match Unicode word characters except decimal digits and underscores.
WORD_PATTERN = re.compile(r"[^\W\d_]+", re.UNICODE)


def sanitize(texts: Iterable[str]) -> list[str]:
    """Return normalized lexical tokens from Markdown messages, preserving token order."""
    words = []

    # Parse messages separately so Markdown syntax cannot span message boundaries.
    for markdown in texts:
        if not isinstance(markdown, str) or not markdown:
            continue

        # Render Markdown to HTML before extracting text, rather than counting markup.
        html = mistune.html(markdown)

        # Extract text nodes, not HTML tags or link attributes.
        plain_text = BeautifulSoup(html, "html.parser").get_text(separator=" ")

        # Tokenize before case folding and NFD decomposition. ASCII encoding with
        # errors ignored removes combining accents and other non-ASCII characters.
        # Tokens that become empty are retained at this stage.
        words.extend(
            unicodedata.normalize("NFD", word.casefold())
            .encode("ascii", "ignore")
            .decode("ascii")
            for word in WORD_PATTERN.findall(plain_text)
        )

    return words
