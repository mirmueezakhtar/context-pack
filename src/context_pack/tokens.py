"""Estimate LLM tokens without a tokenizer download.

Text is cut into the kind of pieces BPE tokenizers use (word parts, numbers, punctuation,
line breaks with their indent) and each kind has a weight. The weights were fitted on 242 files
against o200k_base and checked on 242 other files: 4.1% average error, 7% for 9 out of 10 files.
"characters / 4" has 15% average error on the same files.
"""
from __future__ import annotations

import re

PIECE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+|[^\w\s]+|_+|[^\x00-\x7f]|\n\s*|[ \t]{2,}")


def estimate(text: str) -> int:
    total = 0.0
    for m in PIECE.finditer(text):
        s = m.group()
        c, n = s[0], len(s)
        if not c.isascii():
            total += 2.05 * n
        elif c.isalpha():
            total += 0.823 + 0.068 * max(0, n - 6) + (0.267 if n > 1 and s.isupper() else 0)
        elif c.isdigit():
            total += 1.116 * ((n + 2) // 3)
        elif c == "_":
            total += 0.543
        elif c == "\n":
            total += 1.388
        elif c in " \t":
            total += 2.747
        else:
            total += 0.886 * ((n + 1) // 2)
    return round(total)
