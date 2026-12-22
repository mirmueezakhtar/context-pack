"""Collect the text files of a project, respecting .gitignore."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from fnmatch import translate
from pathlib import Path

from .tokens import estimate

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".idea",
             ".vscode", "dist", "build", "target", ".next", ".nuxt", "coverage", "vendor", ".gradle", ".terraform"}
LOCKS = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Cargo.lock", "go.sum", "composer.lock", "Gemfile.lock", "bun.lockb"}
SECRET_FILES = re.compile(r"^\.env(?!\.(example|sample|template)$)(\..+)?$|\.(pem|key|p12|pfx|keystore|jks)$|^id_(rsa|ed25519|ecdsa)$|^credentials\.json$|^\.npmrc$|^\.pypirc$")
SECRET_TEXT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36}|sk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}|sk_live_\w{16,}|xox[baprs]-[\w-]{20,}")
GENERATED = re.compile(r"\.min\.(js|css)$|\.(map|snap|svg)$")


@dataclass
class File:
    path: str       # relative, with forward slashes
    size: int
    tokens: int
    text: str


class Ignore:
    """The parts of .gitignore syntax people use: globs, **, /anchors, dirs/ and ! exceptions."""

    def __init__(self, lines, base=""):
        self.rules = []
        for raw in lines:
            line = raw.rstrip("\n").rstrip()
            if not line or line.startswith("#"):
                continue
            negate = line.startswith("!")
            line = line[negate:].removeprefix("\\")
            only_dir = line.endswith("/")
            line = line.rstrip("/")
            anchored = "/" in line
            line = line.lstrip("/")
            # translate() treats * as matching slashes too, so do the segments one by one
            parts = ["(?:.+/)?" if p == "**" else translate(p)[4:-3].replace(".*", "[^/]*") for p in line.split("/")]
            if parts[-1] == "(?:.+/)?":  # src/** means everything below src
                parts[-1] = ".+"
            body = ""
            for i, p in enumerate(parts):
                body += p if p == "(?:.+/)?" else p + ("/" if i < len(parts) - 1 else "")
            prefix = re.escape(base + "/") if base else ""
            self.rules.append((re.compile("^" + prefix + ("" if anchored else "(?:.+/)?") + body + "$"), negate, only_dir))

    def match(self, path: str, is_dir: bool):
        hit = None
        for rx, negate, only_dir in self.rules:
            if (is_dir or not only_dir) and rx.match(path):
                hit = not negate
        return hit


def _git_files(root: Path):
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard", "."], capture_output=True, timeout=60)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return sorted({p.decode("utf-8", "replace") for p in r.stdout.split(b"\0") if p}) if r.returncode == 0 else None


def _walk(root: Path):
    out, ignores = [], {}
    for folder, dirs, files in os.walk(root):
        rel = Path(folder).relative_to(root).as_posix()
        rel = "" if rel == "." else rel
        if ".gitignore" in files:
            ignores[rel] = Ignore((Path(folder) / ".gitignore").read_text(errors="replace").splitlines(), rel)

        def ignored(path, is_dir, rel=rel):
            result = None
            for base, ig in ignores.items():
                if not base or rel == base or rel.startswith(base + "/"):
                    hit = ig.match(path, is_dir)
                    result = hit if hit is not None else result
            return bool(result)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not ignored(f"{rel}/{d}".lstrip("/"), True))
        out += [p for f in sorted(files) if not ignored(p := f"{rel}/{f}".lstrip("/"), False)]
    return out


def scan(root: str, include=(), exclude=(), max_file=400_000):
    """(files, skipped) where skipped maps a path to the reason."""
    base = Path(root).resolve()
    if not base.is_dir():
        raise ValueError(f"{root} is not a folder")
    paths = _git_files(base)
    if paths is None:
        paths = _walk(base)
    inc, exc = Ignore(include), Ignore(exclude)

    def wanted(rules, path):
        parents = [path] + ["/".join(path.split("/")[:i]) for i in range(1, path.count("/") + 1)]
        return any(rules.match(p, p != path) for p in parents)
    files, skipped = [], {}
    for path in paths:
        full, name = base / path, path.rsplit("/", 1)[-1]
        if not full.is_file() or full.is_symlink():
            continue
        if SKIP_DIRS.intersection(path.split("/")[:-1]):
            continue
        if (include and not wanted(inc, path)) or (exclude and wanted(exc, path)):
            continue
        size = full.stat().st_size
        if SECRET_FILES.search(name):
            skipped[path] = "secret file"
        elif name in LOCKS:
            skipped[path] = "lockfile"
        elif GENERATED.search(name):
            skipped[path] = "generated"
        elif size > max_file:
            skipped[path] = f"larger than {max_file // 1000} KB"
        else:
            raw = full.read_bytes()
            if b"\0" in raw[:8000]:
                skipped[path] = "binary"
                continue
            text = raw.decode("utf-8", "replace").replace("\r\n", "\n")
            if SECRET_TEXT.search(text):
                skipped[path] = "contains something like an API key"
                continue
            files.append(File(path, size, estimate(text), text))
    return files, skipped
