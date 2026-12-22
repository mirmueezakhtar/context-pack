"""Rank files, strip comments and write the pack."""
from __future__ import annotations

import io
import re
import tokenize
from collections import Counter, defaultdict
from xml.sax.saxutils import quoteattr

from .scan import File
from .tokens import estimate

CODE = {"py", "js", "jsx", "ts", "tsx", "mjs", "cjs", "go", "rs", "java", "kt", "c", "h", "cpp", "hpp", "cs", "php", "rb", "swift", "vue", "svelte"}
C_LIKE = CODE - {"py", "rb", "vue", "svelte"} | {"css", "scss"}
MANIFEST = re.compile(r"(^|/)(pyproject\.toml|package\.json|go\.mod|Cargo\.toml|requirements\.txt|Dockerfile|docker-compose\.ya?ml|Makefile)$")
ENTRY = re.compile(r"(^|/)(main|app|index|server|cli|manage|__main__)\.\w+$")
TEST = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_|[._-](test|spec)\.", re.I)
IMPORT = re.compile(r"""^\s*(?:from\s+([.\w]+)\s+import|import\s+([.\w]+)|.*?(?:from|require\(|import\()\s*["']([^"']+)["'])""", re.M)


def ext(path: str) -> str:
    return path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""


def import_counts(files: list[File]) -> Counter:
    """How many files import each file. Modules are matched by their last name, which is enough for ranking."""
    by_stem = defaultdict(list)
    for f in files:
        parts = f.path.rsplit(".", 1)[0].split("/")
        by_stem[parts[-1]].append(f.path)
        if parts[-1] in ("__init__", "index") and len(parts) > 1:
            by_stem[parts[-2]].append(f.path)
    count = Counter()
    for f in files:
        if ext(f.path) in CODE:
            targets = {re.split(r"[./]", re.sub(r"\.(js|ts|jsx|tsx|mjs|vue)$", "", next(g for g in m.groups() if g)))[-1] for m in IMPORT.finditer(f.text)}
            for t in targets:
                count.update(p for p in by_stem.get(t, []) if p != f.path)
    return count


def rank(files: list[File], focus: str = "") -> list[tuple[float, File]]:
    imported = import_counts(files)
    words = [w for w in re.findall(r"\w+", focus.lower()) if len(w) > 2]
    out = []
    for f in files:
        depth = f.path.count("/")
        score = 10.0 - depth
        if re.match(r"readme", f.path, re.I):
            score += 20
        elif MANIFEST.search(f.path):
            score += 12 - 2 * depth
        if ext(f.path) in CODE:
            score += 6 + 3 * min(imported[f.path], 6)
        if ENTRY.search(f.path):
            score += 5
        if TEST.search(f.path):
            score -= 12
        if re.match(r"(licen[cs]e|changelog)", f.path, re.I):
            score -= 15
        if words:
            low = f.text.lower()
            score += sum(25 * (w in f.path.lower()) + 4 * min(low.count(w), 5) for w in words)
        if f.tokens > 5000:
            score -= f.tokens / 2500
        out.append((score, f))
    return sorted(out, key=lambda x: (-x[0], x[1].path))


def strip_comments(text: str, path: str) -> str:
    kind = ext(path)
    if kind == "py":
        return _strip_python(text)
    if kind in C_LIKE:
        return _strip_c(text)
    return text


def _strip_python(text):
    lines = text.splitlines(keepends=True)
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return text
    for t in reversed(toks):
        if t.type == tokenize.COMMENT and not t.string.startswith("#!"):
            row, col = t.start
            line = lines[row - 1]
            left = line[:col].rstrip()
            lines[row - 1] = left + "\n" if left else ""
    return re.sub(r"\n{3,}", "\n\n", "".join(lines))


def _strip_c(text):
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            j = i + 1
            while j < n and text[j] != c and not (c != "`" and text[j] == "\n"):
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i) and not (i and text[i - 1] in ":\\"):  # keep http:// and regex \//
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", "".join(out)))


def tree(paths: list[str]) -> str:
    root: dict = {}
    for p in paths:
        node = root
        for part in p.split("/"):
            node = node.setdefault(part, {})

    def draw(node, indent=""):
        rows = []
        for name, child in sorted(node.items(), key=lambda x: (not x[1], x[0].lower())):
            rows.append(f"{indent}{name}{'/' if child else ''}")
            rows += draw(child, indent + "  ")
        return rows
    return "\n".join(draw(root))


def render(name: str, chosen: list[File], left_out: list[str], fmt: str) -> str:
    listing = tree([f.path for f in chosen])
    missing = f"{len(left_out)} more files did not fit: {', '.join(left_out[:30])}{' ...' if len(left_out) > 30 else ''}" if left_out else ""
    if fmt == "xml":
        parts = [f"<project name={quoteattr(name)}>", f"<tree>\n{listing}\n</tree>"]
        if missing:
            parts.append(f"<not_included>{missing}</not_included>")
        parts += [f"<file path={quoteattr(f.path)}>\n{f.text.rstrip()}\n</file>" for f in chosen]
        return "\n".join(parts + ["</project>"]) + "\n"
    parts = [f"# {name}\n", f"```\n{listing}\n```\n"]
    if missing:
        parts.append(missing + "\n")
    for f in chosen:
        fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`{3,}", f.text)), default=0))
        parts.append(f"## {f.path}\n\n{fence}{ext(f.path)}\n{f.text.rstrip()}\n{fence}\n")
    return "\n".join(parts)


def build(name, files, max_tokens=None, focus="", strip=False, fmt="markdown"):
    """(text, chosen files, left out paths). The result stays within max_tokens."""
    ranked = [f for _, f in rank(files, focus)]
    if strip:
        ranked = [File(f.path, f.size, estimate(t), t) for f in ranked for t in [strip_comments(f.text, f.path)]]
    if not max_tokens:
        return render(name, ranked, [], fmt), ranked, []
    chosen, left, used = [], [], 60
    for f in ranked:
        cost = f.tokens + estimate(f.path) * 2 + 14
        if used + cost <= max_tokens:
            chosen.append(f)
            used += cost
        else:
            left.append(f.path)
    text = render(name, chosen, left, fmt)
    while chosen and estimate(text) > max_tokens:  # the tree and the list of missing files cost tokens too
        left.insert(0, chosen.pop().path)
        text = render(name, chosen, left, fmt)
    return text, chosen, left
