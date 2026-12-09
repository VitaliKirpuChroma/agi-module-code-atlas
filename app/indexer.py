"""Indexes a repository into the store: finds its files, parses only what changed (by size and mtime), resolves imports, links files by the names they use, ranks them with PageRank and reads git churn."""

import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from kit import Context

from . import gitinfo
from .db import Index
from .graph import pagerank, strongly_connected
from .langs import is_test, language
from .model import Import, Parsed
from .parsers import parse
from .resolve import Resolver
from .walker import list_files

GENERIC_KINDS = ("impl", "namespace", "module")
MAX_LINES_KEPT = 12


@dataclass
class Summary:
    repo_id: int
    root: str
    name: str
    files: int = 0
    parsed: int = 0
    unchanged: int = 0
    removed: int = 0
    failed: int = 0
    too_big: int = 0
    symbols: int = 0
    lines: int = 0
    imports: int = 0
    resolved: int = 0
    import_edges: int = 0
    ref_edges: int = 0
    cycles: int = 0
    new_cycles: int = 0
    source: str = ""
    git: bool = False
    took: float = 0.0
    languages: Dict[str, int] = field(default_factory=dict)


def read_source(path: Path) -> Optional[str]:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\0" in raw[:8192]:
        return None
    text = raw.decode("utf-8", errors="replace")
    if text.startswith("﻿"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _distinct(name: str) -> float:
    weight = 1.0
    if len(name) >= 8 and (re.search(r"[a-z][A-Z]", name) or "_" in name.strip("_")):
        weight = 2.0
    elif len(name) <= 4:
        weight = 0.3
    if name.startswith("_"):
        weight *= 0.3
    return weight


class Indexer:
    def __init__(self, db: Index, *, max_bytes: int = 512 * 1024, extra_ignore: Tuple[str, ...] = (),
                 churn_days: int = 365, use_git: bool = True, clock: Callable[[], float] = time.time):
        self.db = db
        self.max_bytes = max_bytes
        self.extra_ignore = extra_ignore
        self.churn_days = churn_days
        self.use_git = use_git
        self.clock = clock

    def repo_id(self, root: Path) -> int:
        key = str(root)
        row = self.db.one("SELECT id FROM repos WHERE root=?", (key,))
        if row:
            return int(row[0])
        cur = self.db.run("INSERT INTO repos (root, name) VALUES (?, ?)", (key, root.name or key))
        return int(cur.lastrowid)

    def run(self, root: Path, ctx: Optional[Context] = None, force: bool = False) -> Summary:
        ctx = ctx or Context()
        started = self.clock()
        root = Path(root).expanduser().resolve()
        repo_id = self.repo_id(root)
        summary = Summary(repo_id=repo_id, root=str(root), name=root.name or str(root))
        ctx.progress(0, None, "listing files")
        found, summary.source, summary.too_big = list_files(root, max_bytes=self.max_bytes, extra_ignore=self.extra_ignore,
                                                            use_git=self.use_git, check=ctx.check)
        known = {r["path"]: (r["id"], r["size"], r["mtime"]) for r in
                 self.db.rows("SELECT id, path, size, mtime FROM files WHERE repo_id=?", (repo_id,))}
        wanted = {f.path for f in found}
        gone = [known[p][0] for p in known if p not in wanted]
        if gone:
            self._forget(gone)
            summary.removed = len(gone)
        todo = []
        for f in found:
            old = known.get(f.path)
            if old and not force and old[1] == f.size and abs((old[2] or 0) - f.mtime) < 1e-6:
                summary.unchanged += 1
                continue
            todo.append(f)
        total = len(todo)
        for i, f in enumerate(todo, start=1):
            ctx.check()
            if i == 1 or i % 25 == 0 or i == total:
                ctx.progress(i, total, f"parsing {f.path}")
            if self._index_file(repo_id, root, f, known.get(f.path)):
                summary.parsed += 1
            else:
                summary.failed += 1
        ctx.progress(total, total, "linking files")
        self._graph(repo_id, root, summary, ctx)
        ctx.progress(total, total, "reading git history")
        self._churn(repo_id, root, summary, changed=bool(todo or gone))
        stats = self.db.one("SELECT COUNT(*), COALESCE(SUM(lines), 0) FROM files WHERE repo_id=?", (repo_id,))
        summary.files, summary.lines = int(stats[0]), int(stats[1])
        summary.symbols = int(self.db.value("SELECT COUNT(*) FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.repo_id=?",
                                            (repo_id,), 0))
        summary.languages = {r[0]: r[1] for r in self.db.rows(
            "SELECT lang, COUNT(*) FROM files WHERE repo_id=? GROUP BY lang ORDER BY COUNT(*) DESC", (repo_id,))}
        previous = int(self.db.value("SELECT cycles FROM repos WHERE id=?", (repo_id,), 0))
        summary.new_cycles = max(0, summary.cycles - previous)
        summary.took = self.clock() - started
        self.db.run("UPDATE repos SET indexed_at=?, took=?, source=?, files=?, symbols=?, lines=?, cycles=?, has_git=?, "
                    "churn_days=? WHERE id=?",
                    (self.clock(), summary.took, summary.source, summary.files, summary.symbols, summary.lines,
                     summary.cycles, int(summary.git), self.churn_days, repo_id))
        return summary

    def _forget(self, file_ids: List[int]) -> None:
        with self.db.tx() as db:
            for chunk in range(0, len(file_ids), 500):
                ids = file_ids[chunk:chunk + 500]
                marks = ",".join("?" * len(ids))
                if self.db.fts != "like":
                    db.execute(f"DELETE FROM symbol_fts WHERE rowid IN (SELECT id FROM symbols WHERE file_id IN ({marks}))", ids)
                db.execute(f"DELETE FROM files WHERE id IN ({marks})", ids)

    def _index_file(self, repo_id: int, root: Path, f, old) -> bool:
        lang = language(f.path)
        text = read_source(root / f.path)
        ok = text is not None
        parsed = Parsed()
        lines = 0
        if text is not None:
            lines = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
            longest = max((len(line) for line in text.split("\n")), default=0)
            if longest <= 4000:
                try:
                    parsed = parse(text, lang)
                except (RecursionError, ValueError, IndexError):
                    ok = False
        with self.db.tx() as db:
            if old:
                file_id = old[0]
                if self.db.fts != "like":
                    db.execute("DELETE FROM symbol_fts WHERE rowid IN (SELECT id FROM symbols WHERE file_id=?)", (file_id,))
                db.execute("DELETE FROM symbols WHERE file_id=?", (file_id,))
                db.execute("DELETE FROM imports WHERE file_id=?", (file_id,))
                db.execute("DELETE FROM refs WHERE file_id=?", (file_id,))
                db.execute("UPDATE files SET lang=?, size=?, mtime=?, lines=?, sloc=?, complexity=?, package=? WHERE id=?",
                           (lang, f.size, f.mtime, lines, parsed.sloc, parsed.complexity, parsed.package, file_id))
            else:
                cur = db.execute("INSERT INTO files (repo_id, path, lang, size, mtime, lines, sloc, complexity, package) "
                                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                 (repo_id, f.path, lang, f.size, f.mtime, lines, parsed.sloc, parsed.complexity, parsed.package))
                file_id = cur.lastrowid
            for s in parsed.symbols:
                cur = db.execute("INSERT INTO symbols (file_id, name, kind, line, end_line, signature, parent, doc, exported, flags) "
                                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                 (file_id, s.name, s.kind, s.line, max(s.line, s.end_line or s.line), s.signature, s.parent,
                                  s.doc, int(bool(s.exported)), s.flags))
                if self.db.fts != "like":
                    db.execute("INSERT INTO symbol_fts (rowid, name, signature) VALUES (?, ?, ?)",
                               (cur.lastrowid, s.name, s.signature))
            db.executemany("INSERT INTO imports (file_id, spec, names, line, local) VALUES (?, ?, ?, ?, ?)",
                           [(file_id, i.spec, ",".join(i.names), i.line, int(i.local)) for i in parsed.imports])
            db.executemany("INSERT INTO refs (file_id, name, count, lines) VALUES (?, ?, ?, ?)",
                           [(file_id, name, len(where), ",".join(str(n) for n in sorted(set(where))[:MAX_LINES_KEPT]))
                            for name, where in parsed.refs.items()])
        return ok

    def _graph(self, repo_id: int, root: Path, summary: Summary, ctx: Context) -> None:
        files = self.db.rows("SELECT id, path, lang, package FROM files WHERE repo_id=?", (repo_id,))
        id_of = {r["path"]: r["id"] for r in files}
        lang_of = {r["id"]: r["lang"] for r in files}
        path_of = {r["id"]: r["path"] for r in files}

        def read(rel: str) -> Optional[str]:
            p = root / rel
            try:
                return p.read_text(encoding="utf-8", errors="replace") if p.is_file() and p.stat().st_size < 1 << 20 else None
            except OSError:
                return None
        resolver = Resolver(id_of, read, {r["path"]: r["package"] for r in files})
        weights: Dict[Tuple[int, int, str], float] = defaultdict(float)
        specs: Dict[Tuple[int, int], str] = {}
        imports = self.db.rows("SELECT i.id, i.file_id, i.spec, i.names, i.local, i.targets FROM imports i JOIN files f ON f.id=i.file_id "
                               "WHERE f.repo_id=?", (repo_id,))
        summary.imports = len(imports)
        changed_targets: List[Tuple[str, int]] = []
        for n, row in enumerate(imports):
            if n % 2000 == 0:
                ctx.check()
            src = row["file_id"]
            names = [x for x in (row["names"] or "").split(",") if x]
            targets = resolver.resolve(path_of[src], lang_of[src], Import(row["spec"], 0, names, bool(row["local"])))
            if targets:
                summary.resolved += 1
            joined = "\n".join(targets)
            if joined != (row["targets"] or ""):
                changed_targets.append((joined, row["id"]))
            for t in targets:
                dst = id_of[t]
                weights[(src, dst, "import")] += 1.0 / len(targets)
                specs.setdefault((src, dst), row["spec"])
        defs: Dict[str, set] = defaultdict(set)
        for row in self.db.rows("SELECT s.name, s.file_id FROM symbols s JOIN files f ON f.id=s.file_id "
                                "WHERE f.repo_id=? AND s.kind NOT IN (?, ?, ?)", (repo_id,) + GENERIC_KINDS):
            if len(row[0]) >= 3:
                defs[row[0]].add(row[1])
        for row in self.db.rows("SELECT r.file_id, r.name, r.count FROM refs r JOIN files f ON f.id=r.file_id "
                                "WHERE f.repo_id=? AND r.name IN (SELECT s.name FROM symbols s JOIN files g ON g.id=s.file_id "
                                "WHERE g.repo_id=?)", (repo_id, repo_id)):
            owners = defs.get(row[1])
            if not owners or len(owners) > 8:
                continue
            targets = owners - {row[0]}
            if not targets:
                continue
            w = math.sqrt(row[2]) * _distinct(row[1]) / len(owners)
            for t in targets:
                weights[(row[0], t, "ref")] += w
        ctx.check()
        rows = [(repo_id, s, d, k, round(w, 4), specs.get((s, d)) if k == "import" else None) for (s, d, k), w in weights.items()]
        with self.db.tx() as db:
            db.execute("DELETE FROM edges WHERE repo_id=?", (repo_id,))
            db.executemany("INSERT INTO edges (repo_id, src, dst, kind, weight, spec) VALUES (?, ?, ?, ?, ?, ?)", rows)
            db.executemany("UPDATE imports SET targets=? WHERE id=?", changed_targets)
        summary.import_edges = sum(1 for r in rows if r[3] == "import")
        summary.ref_edges = len(rows) - summary.import_edges
        combined: Dict[Tuple[int, int], float] = defaultdict(float)
        for (s, d, k), w in weights.items():
            combined[(s, d)] += (2.0 * w if k == "import" else w) * (0.25 if is_test(path_of[s]) else 1.0)
        ranks = pagerank(list(path_of), [(s, d, w) for (s, d), w in combined.items()])
        with self.db.tx() as db:
            db.executemany("UPDATE files SET rank=? WHERE id=?", [(r, i) for i, r in ranks.items()])
        summary.cycles = len(strongly_connected(list(path_of), [(s, d) for (s, d, k) in weights if k == "import"]))

    def _churn(self, repo_id: int, root: Path, summary: Summary, changed: bool) -> None:
        if not self.use_git or self.churn_days <= 0:
            return
        current = gitinfo.head(root)
        if not current:
            return
        summary.git = True
        row = self.db.one("SELECT head, churn_days FROM repos WHERE id=?", (repo_id,))
        if row and row["head"] == current and row["churn_days"] == self.churn_days and not changed:
            return
        history = gitinfo.churn(root, self.churn_days)
        if history is None:
            return
        files = self.db.rows("SELECT id, path FROM files WHERE repo_id=?", (repo_id,))
        with self.db.tx() as db:
            db.executemany("UPDATE files SET commits=?, churn=?, authors=? WHERE id=?",
                           [(history.commits.get(r["path"], 0), history.lines.get(r["path"], 0),
                             len(history.authors.get(r["path"], ())), r["id"]) for r in files])
            db.execute("UPDATE repos SET head=? WHERE id=?", (current, repo_id))
