import json
import subprocess

import pytest

from context_pack import build, estimate, rank, scan, strip_comments
from context_pack.cli import main, size
from context_pack.scan import Ignore


@pytest.fixture
def repo(tmp_path):
    files = {
        "README.md": "# Shop\nA small shop.\n",
        ".gitignore": "*.log\n/private/\n!keep.log\n",
        "app.py": "from shop.cart import total\n# start\nprint(total([1]))\n",
        "shop/__init__.py": "",
        "shop/cart.py": "from shop.tax import tax\n\ndef total(items):\n    return sum(items) + tax(items)  # with tax\n",
        "shop/tax.py": "def tax(items):\n    return 0.17 * sum(items)\n",
        "shop/admin.py": "from shop.tax import tax\n",
        "tests/test_cart.py": "from shop.cart import total\n",
        "debug.log": "x", "keep.log": "keep", "private/a.txt": "x", "sub/private/b.txt": "fine",
        "package-lock.json": "{}", ".env": "PASSWORD=1", ".env.example": "PASSWORD=",
        "node_modules/x/index.js": "x", "keys.txt": "AKIAABCDEFGHIJKLMNOP",
    }
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\0\0")
    return tmp_path


EXPECTED = {"README.md", ".gitignore", "app.py", "shop/__init__.py", "shop/cart.py", "shop/tax.py", "shop/admin.py", "tests/test_cart.py",
            "keep.log", "sub/private/b.txt", ".env.example"}


def test_walk_and_git_agree(repo):
    files, skipped = scan(str(repo))
    assert {f.path for f in files} == EXPECTED
    assert skipped[".env"] == "secret file" and skipped["package-lock.json"] == "lockfile"
    assert skipped["logo.png"] == "binary" and "API key" in skipped["keys.txt"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert {f.path for f in scan(str(repo))[0]} == EXPECTED


@pytest.mark.parametrize("rule,path,is_dir,hit", [
    ("*.log", "a/b.log", False, True), ("/a.txt", "x/a.txt", False, None), ("docs/", "docs", True, True), ("docs/", "docs", False, None),
    ("src/*.py", "src/a.py", False, True), ("src/*.py", "src/x/a.py", False, None), ("src/**", "src/x/a.py", False, True), ("**/x.py", "a/b/x.py", False, True),
    ("a?c", "abc", False, True), ("[ab].txt", "b.txt", False, True), ("a.b", "axb", False, None),
])
def test_ignore_rules(rule, path, is_dir, hit):
    assert Ignore([rule]).match(path, is_dir) is hit


def test_include_exclude(repo):
    assert {f.path for f in scan(str(repo), ["shop/"])[0]} == {p for p in EXPECTED if p.startswith("shop/")}
    assert {f.path for f in scan(str(repo), ["*.py"], ["tests/"])[0]} == {"app.py", "shop/__init__.py", "shop/cart.py", "shop/tax.py", "shop/admin.py"}


def test_ranking(repo):
    order = [f.path for _, f in rank(scan(str(repo))[0])]
    assert order[0] == "README.md"
    assert order.index("shop/tax.py") < order.index("shop/admin.py") < order.index("tests/test_cart.py")
    assert rank(scan(str(repo))[0], "admin panel")[0][1].path == "shop/admin.py"


def test_budget_is_kept(repo):
    files, _ = scan(str(repo))
    for limit in (200, 260, 400):
        text, chosen, left = build("shop", files, limit)
        assert estimate(text) <= limit
        assert len(chosen) + len(left) == len(files)
    assert build("shop", files)[2] == []


def test_formats(repo):
    files, _ = scan(str(repo), ["app.py"])
    assert "## app.py\n\n```py\n" in build("shop", files)[0]
    xml = build("a & b", files, fmt="xml")[0]
    assert xml.startswith('<project name="a &amp; b">') and '<file path="app.py">' in xml


def test_fence_grows_when_file_has_fences(tmp_path):
    (tmp_path / "a.md").write_text("```\ncode\n```\n")
    assert "````md" in build("x", scan(str(tmp_path))[0])[0]


def test_strip_python_comments():
    src = "#!/usr/bin/env python\nx = '# no'  # yes\n# gone\ny = 1\n"
    assert strip_comments(src, "a.py") == "#!/usr/bin/env python\nx = '# no'\ny = 1\n"
    assert strip_comments("def broken(:\n# c", "a.py") == "def broken(:\n# c"


def test_strip_c_comments():
    src = "const u = 'http://a.b'; // link\n/* block\n */ let s = \"/* no */\"; // x\n"
    assert strip_comments(src, "a.js") == "const u = 'http://a.b';\n let s = \"/* no */\";\n"


@pytest.mark.parametrize("text,real", [
    ("Hello world, this is a short sentence.", 9), ("def add(a, b):\n    return a + b\n", 13), ("x" * 0, 0),
])
def test_estimate_small(text, real):
    assert abs(estimate(text) - real) <= 3


def test_size_argument():
    assert size("20k") == 20000 and size("1.5m") == 1_500_000 and size("12,000") == 12000
    with pytest.raises(Exception, match="not a number"):
        size("many")


def test_cli(repo, capsys):
    assert main(["stats", str(repo), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["tokens"] > 50
    out = repo / "pack.md"
    for _ in range(2):  # the second run must not include the first pack
        assert main(["pack", str(repo), "-o", str(out), "-t", "2k", "--strip-comments"]) == 0
    assert "## pack.md" not in out.read_text() and "# with tax" not in out.read_text()
    assert ".env" in capsys.readouterr().err
    assert main(["stats", "/no/such"]) == 2
    main(["stats", str(repo)])
    assert "folders" in capsys.readouterr().out
