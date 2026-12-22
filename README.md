# context-pack

![tests](https://github.com/mirmueezakhtar/context-pack/actions/workflows/tests.yml/badge.svg)

Two commands for people who work with LLMs on code:

- `context-pack stats` shows which folders and files would eat your context window
- `context-pack pack` puts the most useful files of a repo into one document that fits a token budget

```
$ context-pack stats forensicx -n 3
122,342 tokens in 60 files, 61.2% of a 200,000 token window

folders
     42,563  34.8%  ########                  frontend/
     42,024  34.3%  ########                  backend/
     41,978  34.3%  ########                  frontend/src/

files
      9,760   8.0%  ##                        backend/forensicx/main.py
      7,419   6.1%  #                         backend/forensicx/reports.py
      7,059   5.8%  #                         scripts/make_device_case.py

skipped: 1 lockfile
```

## Install

```bash
pip install git+https://github.com/mirmueezakhtar/context-pack
```

No dependencies, no API key, no tokenizer download.

## Packing

```bash
context-pack pack -t 30k -o context.md              # best files that fit in 30,000 tokens
context-pack pack -t 30k -f "login session bug"     # files about your task come first
context-pack pack -i "src/**" -x "*.css"            # only some files
context-pack pack --strip-comments --format xml     # smaller, with <file path="..."> tags
```

The document starts with the file tree, then a list of what did not fit, then the files. The model can see that something is missing and ask for it.

### Which files are picked

Each file gets a score, highest first, until the budget is full:

- README and project files (`pyproject.toml`, `package.json`, ...) near the root
- code that many other files import
- entry points such as `main.py`, `app.js`, `cli.py`
- with `--focus`, files whose name or text contains your words. This weighs more than everything else
- tests, licenses, very large and deeply nested files go down

A file that does not fit is skipped and smaller ones after it are still tried.

### What is never packed

`.gitignore` is respected. Lockfiles, binaries, minified files and build folders are left out. So are `.env` files, private keys and any file containing something that looks like an API key. The names of those files are printed, so you notice.

## Token counts

Real tokenizers need a vocabulary file of a few megabytes. I wanted something that works offline right after install, so `tokens.py` cuts the text into word parts, numbers, punctuation and line breaks, and gives each kind a weight.

I fitted the weights on 242 files (Python, JS, Markdown, JSON, CSS, HTML, TypeScript) against OpenAI's `o200k_base`, then measured on 242 other files:

| Method | Average error | 9 of 10 files are within |
|---|---:|---:|
| this estimate | 4.1% | 7.0% |
| characters / 4 | 15.0% | 28.1% |

Other models use other tokenizers and can be 10 to 20% higher for the same text. Leave some room in the budget.

`context-pack count file.txt` or `cat file | context-pack count` prints the number for one text.

## All options

| Command | Options |
|---|---|
| `stats [PATH]` | `-n TOP`, `-w WINDOW` (default 200k), `--json`, `-i`, `-x` |
| `pack [PATH]` | `-t MAX_TOKENS`, `-f WORDS`, `--strip-comments`, `--format markdown\|xml`, `-o FILE`, `-i`, `-x` |
| `count [FILE]` | |

`-i` and `-x` take patterns like in `.gitignore` and can be repeated.

## Limitations

- Import detection goes by module name. Two files called `utils.py` share their count.
- Comment stripping covers Python and C-like languages. A `//` inside a JavaScript regex can confuse it, so do not use the output as source code.
- Files are packed whole. It does not cut a large file into its important functions.

[Repomix](https://github.com/yamadashy/repomix) is the bigger tool for this and has more output styles. I made this one because I wanted a hard token limit with ranking, in plain Python.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT
