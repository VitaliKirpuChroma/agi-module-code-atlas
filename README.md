<p align="center">
  <a href="https://www.sinnon.net"><img src=".github/logo.svg" width="84" height="84" alt="SINNON.NET AGI"></a>
</p>

<h1 align="center">Code Atlas</h1>

<p align="center"><b>A map of any code repository for you and your agent: a ranked repo map that fits a token budget, symbol search, references, import cycles, git hotspots, dead code and a galaxy of the code to explore.</b></p>

<p align="center">
  <a href="../../actions/workflows/ci.yml"><img src="../../actions/workflows/ci.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://www.sinnon.net"><img src="https://img.shields.io/badge/for-SINNON.NET%20AGI-1f5fbf?logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNiAyNiI+PGRlZnM+PHJhZGlhbEdyYWRpZW50IGlkPSJjb3JlIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPjxzdG9wIG9mZnNldD0iMCIgc3RvcC1jb2xvcj0iI2ZmZmZmZiIvPjxzdG9wIG9mZnNldD0iLjM1IiBzdG9wLWNvbG9yPSIjOWZkMGZmIi8+PHN0b3Agb2Zmc2V0PSIxIiBzdG9wLWNvbG9yPSIjNGQ5ZmZmIiBzdG9wLW9wYWNpdHk9IjAiLz48L3JhZGlhbEdyYWRpZW50PjwvZGVmcz48cGF0aCBmaWxsPSIjZTlmMWZmIiBzdHJva2U9IiMwMDAwMDAzZCIgc3Ryb2tlLXdpZHRoPSIuMzUiIHN0cm9rZS1saW5lam9pbj0icm91bmQiIGQ9Ik0xMyAuMyAyNCA2LjY1IDEzIDEzIDIgNi42NVoiLz48cGF0aCBmaWxsPSIjMGExNDI2IiBkPSJNMiAxOS4zNSAxMyAyNS43IDEzIDEzIDIgNi42NVoiLz48cGF0aCBmaWxsPSIjMWY1ZmJmIiBkPSJNMjQgMTkuMzUgMTMgMjUuNyAxMyAxMyAyNCA2LjY1WiIvPjxwYXRoIGZpbGw9Im5vbmUiIHN0cm9rZT0iIzRkOWZmZiIgc3Ryb2tlLXdpZHRoPSIuNyIgZD0iTTQuMiA5LjZ2Ni44TTYuNiAxMXY2LjhNOC45IDEyLjR2Ni44TTE3LjEgMTIuNHY2LjhNMTkuNCAxMXY2LjhNMjEuOCA5LjZ2Ni44IiBvcGFjaXR5PSIuNTUiLz48Y2lyY2xlIGN4PSIxMyIgY3k9IjEzIiByPSI1IiBmaWxsPSJ1cmwoI2NvcmUpIi8+PGNpcmNsZSBjeD0iMTMiIGN5PSIxMyIgcj0iMS42IiBmaWxsPSIjZmZmIi8+PC9zdmc+Cg==" alt="For SINNON.NET AGI"></a>
</p>

<p align="center">
  <a href="https://www.sinnon.net"><b>sinnon.net</b></a> ·
  <a href="https://www.sinnon.net/support">Request a module or a feature</a> ·
  <a href="https://www.sinnon.net/support">Something does not work</a>
</p>

<p align="center">
  <img src="docs/screenshot.png" width="900" alt="The galaxy: the ten public module repos as ten clusters of files and their imports">
</p>

<p align="center">
  <img src="docs/selected.png" width="900" alt="One file selected: the files that import it light up, with its outline beside">
</p>

## What it does for you

Point it at a folder of code and it reads every source file once, then keeps
up by re-reading only what changed. After that your agent can:

- get a **repo map**: the files that matter most, ranked by how much the rest
  of the code depends on them, with their key classes and functions, cut to
  fit the tokens you give it. Ask it to focus on a file and the map centres on
  what that file touches.
- **find a symbol** by a rough name (`mkeng` finds `make_engine`), see a file's
  **outline**, and see where a name is **used**.
- see a file's **imports and importers**, and every **import cycle**.
- find **hotspots**: files that change often (from git history) and are big
  and complex, where bugs and slow changes live.
- find **dead code**: definitions nothing uses, each with how sure it is.

And you get a page: the whole repository as a **galaxy**, one star per file,
sized by importance and coloured by folder or language, with the imports
between them. Zoom, pan, search to fly to a file, click a star for its outline
and neighbours, and save the view as a PNG. Tabs show the hotspots, the cycles
and the numbers.

It understands Python (through `ast`), JavaScript and TypeScript, Go, Java,
Kotlin, C#, Rust, C and C++, Ruby and PHP. It respects `.gitignore` and skips
vendored and build folders (`node_modules`, `vendor`, `dist`, `target`...).
Imports are resolved for relative paths, Python packages, the Go module in
`go.mod`, and `tsconfig.json` paths.

## Try it

- "Index C:\code\shop and give me a map of it in 1500 tokens."
- "Where is `PaymentService` used, and what does its file import?"
- "Which files in shop are hotspots, and is there dead code I can delete?"

## Tools

| Tool | What it does |
|---|---|
| `index_repo` | Index a folder (only what changed since last time); runs as a job with progress |
| `get_repo_map` | The most important files and their key symbols, within a token budget; can focus on files or a folder |
| `find_symbol` | Find classes, functions and methods by a rough name |
| `show_outline` | A file's symbols with signatures and line numbers, its imports and importers |
| `find_references` | Where a name is used (matched by name, not by type: it says so) |
| `show_dependencies` | A file's imports and importers, or the import cycles (`mode: cycles`) |
| `find_hotspots` | Files ranked by git churn × size × complexity |
| `find_dead_code` | Definitions nothing uses, with high, medium or low confidence |
| `get_stats` | Languages, sizes, the most central and biggest files |
| `get_job`, `cancel_job` | Follow or stop an indexing job |

Every reading tool is read-only. Long lists come in pages (`limit`, `offset`).

## Settings

| Setting | Default | What |
|---|---|---|
| Repo map size (tokens) | 2048 | The map's size when the agent does not say |
| Git history window (days) | 365 | How far back hotspots look; 0 turns git off |
| Largest file to index (KB) | 512 | Bigger files (usually generated) are skipped |
| Also ignore | (empty) | Extra patterns to skip, comma-separated, like `docs/*, *.generated.ts` |

## Events

| Event | When |
|---|---|
| `index_done` | A repository was indexed (key: its folder; text: the counts) |
| `cycles_found` | Indexing found new import cycles (key: the repository folder) |

Automations can start on `agi.code_atlas.index_done` and `agi.code_atlas.cycles_found`.

## Privacy

It only reads your code: it never changes, moves or runs it. It runs `git`
read-only (`ls-files`, `log`, `rev-parse`) when the folder is a git
repository. The index (file names, symbol names and signatures, the first
line of doc comments) stays in a SQLite file in its own data folder on this
computer. Pictures you save from the galaxy go to its output folder. Nothing
is sent anywhere, except the two events above to your own AGI.

## Layout

```
main.py               wires the parts together and serves
module.json           id, run, page, settings, events
app/
  langs.py            file extensions to languages
  walker.py           which files to read: git ls-files or a walk with .gitignore rules
  parsers/            mask.py blanks comments and strings; indented.py (Python via ast, Ruby);
                      curly.py (JS/TS, Go, Java/Kotlin/C#, Rust, C/C++, PHP); engine.py shared
  resolve.py          import specs to files
  graph.py            PageRank, strongly connected components, shortest cycle
  gitinfo.py          churn from git log --numstat
  db.py               SQLite schema, FTS5 (LIKE when FTS5 is missing)
  indexer.py          the incremental index job
  atlas.py            the queries the tools and the page share
  repomap.py          the budgeted repo map
  service.py          jobs, settings and events around the indexer
  tools/              the tools
  routes.py           the page's JSON routes
ui/                   the page: app.js (galaxy, tabs) and app.css
kit/                  the module kit (copied, not edited)
tests/                unit tests on a temp repository in ten languages
```

## Tests

```
python -m unittest -v
```

They build a small repository in ten languages in a temp folder and check the
parsers, import resolution, that the most depended-on files rank highest, that
the repo map stays within its budget, that the import cycle is found, that a
second index only re-reads changed files, hotspots from a real git history
(when git is installed), every tool and the page's routes. No network.

## License

MIT, see `LICENSE`.
