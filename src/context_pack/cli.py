from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from . import __version__, build, estimate, scan


def size(text: str) -> int:
    """20000, 20k or 1.5m"""
    text = text.lower().replace(",", "").replace("_", "")
    factor = {"k": 1000, "m": 1_000_000}.get(text[-1:], 1)
    try:
        n = int(float(text.rstrip("km")) * factor)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a number like 20000 or 20k")
    if n < 200:
        raise argparse.ArgumentTypeError("give at least 200 tokens")
    return n


def folder_totals(files) -> Counter:
    total = Counter()
    for f in files:
        parts = f.path.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            total["/".join(parts[:i]) + "/"] += f.tokens
    return total


def stats(files, skipped, top, window):
    total = sum(f.tokens for f in files)
    if not files:
        print("no text files found")
        return
    print(f"{total:,} tokens in {len(files)} files, {total / window:.1%} of a {window:,} token window\n")

    def table(title, rows):
        print(title)
        for name, n in rows:
            bar = "#" * round(24 * n / total)
            print(f"  {n:>9,}  {n / total:>5.1%}  {bar:<24}  {name}")
        print()
    folders = folder_totals(files)
    if folders:
        table("folders", folders.most_common(top))
    table("files", sorted(((f.path, f.tokens) for f in files), key=lambda x: -x[1])[:top])
    if skipped:
        why = Counter(skipped.values())
        print("skipped: " + ", ".join(f"{n} {r}" for r, n in why.most_common()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="context-pack", description="See what eats your context window, or pack a repo into a token budget.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("path", nargs="?", default=".")
    common.add_argument("-i", "--include", action="append", default=[], metavar="GLOB", help="only these files, e.g. 'src/**' or '*.py'")
    common.add_argument("-x", "--exclude", action="append", default=[], metavar="GLOB")
    s = sub.add_parser("stats", parents=[common], help="tokens per folder and file")
    s.add_argument("-n", "--top", type=int, default=10)
    s.add_argument("-w", "--window", type=size, default=200_000, help="context window to compare with, default 200k")
    s.add_argument("--json", action="store_true")
    p = sub.add_parser("pack", parents=[common], help="write the most useful files into one document")
    p.add_argument("-t", "--max-tokens", type=size, help="budget such as 30k")
    p.add_argument("-f", "--focus", default="", help="words about your task, matching files come first")
    p.add_argument("--strip-comments", action="store_true")
    p.add_argument("--format", choices=["markdown", "xml"], default="markdown")
    p.add_argument("-o", "--output", help="file to write, default stdout")
    c = sub.add_parser("count", help="estimate tokens of a file or stdin")
    c.add_argument("path", nargs="?", default="-")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "count":
            print(estimate(sys.stdin.read() if a.path == "-" else Path(a.path).read_text(encoding="utf-8", errors="replace")))
            return 0
        files, skipped = scan(a.path, a.include, a.exclude)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.cmd == "stats":
        if a.json:
            print(json.dumps({"tokens": sum(f.tokens for f in files), "files": {f.path: f.tokens for f in files}, "skipped": skipped}, indent=2))
        else:
            stats(files, skipped, a.top, a.window)
        return 0
    if a.output:  # do not pack the previous pack
        out = Path(a.output).resolve()
        files = [f for f in files if (Path(a.path).resolve() / f.path) != out]
    text, chosen, left = build(Path(a.path).resolve().name, files, a.max_tokens, a.focus, a.strip_comments, a.format)
    if a.output:
        Path(a.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    print(f"about {estimate(text):,} tokens, {len(chosen)} files packed, {len(left)} left out", file=sys.stderr)
    leaks = [p for p, why in skipped.items() if "secret" in why or "API key" in why]
    if leaks:
        print("kept out because of possible secrets: " + ", ".join(leaks), file=sys.stderr)
    return 0
