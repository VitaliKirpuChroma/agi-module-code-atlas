"""The read side of the index: which repository, which file, symbol search, outlines, references, dependencies, cycles, hotspots, dead code, stats and the galaxy graph."""

import difflib
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from kit import ToolError

from .db import Index
from .graph import shortest_cycle, strongly_connected
from .langs import is_test
from .parsers.engine import KEYWORDS

DEAD_KINDS = ("function", "method", "class", "struct", "interface", "enum", "type", "trait", "const", "var", "macro",
              "object", "record")
ENTRY_NAMES = frozenset("""main Main __init__ __new__ __call__ __post_init__ init setup setUp tearDown teardown constructor
toString equals hashCode String Error ServeHTTP run handle render setUpClass tearDownClass default new drop fmt from into
Dispose GetHashCode Equals ToString finalize initialize to_s inspect each call configure app module exports""".split())
FRAMEWORK_DECORATORS = re.compile(r"@(app|router|bp|blueprint|api|pytest|click|celery|task|shared_task|receiver|register|"
                                  r"route|get|post|put|delete|patch|fixture|property|staticmethod|classmethod|validator|"
                                  r"field_validator|cached_property|override|abstractmethod|command|group)")


def norm(name: str) -> str:
    return re.sub(r"[^\w$]", "", name)


class Atlas:
    def __init__(self, db: Index):
        self.db = db

    def repos(self) -> List[dict]:
        return [dict(r) for r in self.db.rows("SELECT * FROM repos WHERE indexed_at IS NOT NULL ORDER BY indexed_at DESC")]

    def repo(self, spec: str = "") -> dict:
        repos = self.repos()
        if not repos:
            raise ToolError("Nothing is indexed yet. Call index_repo with path set to the repository folder first.")
        spec = (spec or "").strip().strip('"')
        if not spec:
            return repos[0]
        if spec.isdigit():
            for r in repos:
                if r["id"] == int(spec):
                    return r
        try:
            resolved = str(Path(spec).expanduser().resolve())
        except (OSError, RuntimeError):
            resolved = spec
        for r in repos:
            if r["root"] == resolved or r["root"].lower() == resolved.lower():
                return r
        low = spec.lower()
        named = [r for r in repos if r["name"].lower() == low or r["root"].lower().endswith(low.replace("/", "\\"))
                 or r["root"].lower().endswith(low)]
        if named:
            return named[0]
        known = ", ".join(f"{r['name']} ({r['root']})" for r in repos[:8])
        raise ToolError(f"No indexed repository matches '{spec}'. Indexed: {known}. Call index_repo with its path to add it.")

    def file(self, repo: dict, path: str) -> dict:
        rel = (path or "").strip().strip('"').replace("\\", "/")
        root = repo["root"].replace("\\", "/")
        if Path(rel).is_absolute() and not rel.lower().startswith(root.lower() + "/"):
            try:
                rel = Path(rel).resolve().relative_to(Path(repo["root"]).resolve()).as_posix()
            except (OSError, ValueError):
                pass
        if rel.lower().startswith(root.lower() + "/"):
            rel = rel[len(root) + 1:]
        while rel.startswith("./"):
            rel = rel[2:]
        rel = rel.lstrip("/")
        row = self.db.one("SELECT * FROM files WHERE repo_id=? AND path=?", (repo["id"], rel))
        if row:
            return dict(row)
        rows = self.db.rows("SELECT * FROM files WHERE repo_id=? AND (path LIKE ? OR path LIKE ?) ORDER BY rank DESC LIMIT 5",
                            (repo["id"], "%/" + rel, rel + "%"))
        if len(rows) == 1 or rows and rows[0]["path"].endswith("/" + rel):
            return dict(rows[0])
        paths = [r[0] for r in self.db.rows("SELECT path FROM files WHERE repo_id=?", (repo["id"],))]
        near = [p for p in paths if rel.lower() in p.lower()][:5] or difflib.get_close_matches(rel, paths, 5, 0.4)
        hint = f" Did you mean: {', '.join(near)}?" if near else " Call find_symbol or get_repo_map to find it."
        raise ToolError(f"No file '{path}' in {repo['name']}.{hint}")

    def find_symbols(self, repo: dict, query: str, kind: str = "", limit: int = 20, offset: int = 0) -> Tuple[List[dict], int]:
        q = query.strip()
        parent = ""
        for sep in ("::", ".", "#", "->"):
            if sep in q:
                parent, q = q.rsplit(sep, 1)
                parent = parent.split(sep)[-1]
                break
        if not q:
            raise ToolError("Give a symbol name to look for, like UserService or parse_args.")
        rid = repo["id"]
        base = ("SELECT s.*, f.path, f.rank, f.lang FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.repo_id=?"
                + (" AND s.kind=?" if kind else ""))
        args: List[Any] = [rid] + ([kind] if kind else [])
        found: Dict[int, dict] = {}
        for r in self.db.rows(base + " AND s.name LIKE ? LIMIT 2000", args + [f"%{q}%"]):
            found[r["id"]] = dict(r)
        if self.db.fts != "like" and len(found) < 50:
            try:
                if self.db.fts == "trigram" and len(q) >= 3:
                    match = '"' + q.replace('"', '""') + '"'
                else:
                    match = '"' + re.sub(r"\W", "", q) + '"*'
                rows = self.db.rows(base + " AND s.id IN (SELECT rowid FROM symbol_fts WHERE symbol_fts MATCH ? LIMIT 500)",
                                    args + [match])
                for r in rows:
                    found.setdefault(r["id"], dict(r))
            except Exception:
                pass
        if len(found) < limit + offset:
            names = [r[0] for r in self.db.rows("SELECT DISTINCT s.name FROM symbols s JOIN files f ON f.id=s.file_id "
                                                "WHERE f.repo_id=?", (rid,))]
            low = q.lower()
            pattern = re.compile(".*?".join(re.escape(c) for c in low))
            fuzzy = [n for n in names if pattern.search(n.lower())]
            fuzzy += difflib.get_close_matches(q, names, 10, 0.6)
            fuzzy = list(dict.fromkeys(fuzzy))[:300]
            if fuzzy:
                marks = ",".join("?" * len(fuzzy))
                for r in self.db.rows(base + f" AND s.name IN ({marks})", args + fuzzy):
                    found.setdefault(r["id"], dict(r))
        low = q.lower()
        subsequence = re.compile(".*?".join(re.escape(c) for c in low))

        def score(r: dict) -> Tuple:
            name = r["name"].lower()
            tier = (0 if name == low else 1 if name.startswith(low) else 2 if low in name
                    else 3 if subsequence.search(name) else 4)
            similarity = difflib.SequenceMatcher(None, low, name).ratio()
            match_parent = 0 if parent and r["parent"] and r["parent"].lower() == parent.lower() else 1
            return (match_parent if parent else 0, tier, -similarity, -(r["rank"] or 0), r["path"], r["line"])
        ranked = sorted(found.values(), key=score)
        if parent:
            with_parent = [r for r in ranked if (r["parent"] or "").lower() == parent.lower()]
            ranked = with_parent or ranked
        return ranked[offset:offset + limit], len(ranked)

    def outline(self, file: dict) -> List[dict]:
        return [dict(r) for r in self.db.rows("SELECT * FROM symbols WHERE file_id=? ORDER BY line, id", (file["id"],))]

    def references(self, repo: dict, name: str) -> Tuple[List[dict], List[dict]]:
        key = norm(name.split(".")[-1].split("::")[-1])
        uses = [dict(r) for r in self.db.rows(
            "SELECT f.path, f.rank, r.count, r.lines FROM refs r JOIN files f ON f.id=r.file_id "
            "WHERE f.repo_id=? AND r.name=? ORDER BY r.count DESC, f.rank DESC", (repo["id"], key))]
        defs = [dict(r) for r in self.db.rows(
            "SELECT s.*, f.path FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.repo_id=? AND s.name IN (?, ?) "
            "ORDER BY f.rank DESC", (repo["id"], key, name))]
        return uses, defs

    def imports_of(self, file: dict) -> List[dict]:
        return [{"spec": r["spec"], "line": r["line"], "targets": [t for t in (r["targets"] or "").split("\n") if t]}
                for r in self.db.rows("SELECT spec, line, targets FROM imports WHERE file_id=? ORDER BY line", (file["id"],))]

    def importers(self, file: dict) -> List[dict]:
        return [dict(r) for r in self.db.rows(
            "SELECT f.path, e.spec, f.rank FROM edges e JOIN files f ON f.id=e.src WHERE e.dst=? AND e.kind='import' "
            "ORDER BY f.rank DESC", (file["id"],))]

    def ref_neighbours(self, file: dict, limit: int = 8) -> Tuple[List[dict], List[dict]]:
        out = [dict(r) for r in self.db.rows(
            "SELECT f.path, e.weight FROM edges e JOIN files f ON f.id=e.dst WHERE e.src=? AND e.kind='ref' "
            "ORDER BY e.weight DESC LIMIT ?", (file["id"], limit))]
        inc = [dict(r) for r in self.db.rows(
            "SELECT f.path, e.weight FROM edges e JOIN files f ON f.id=e.src WHERE e.dst=? AND e.kind='ref' "
            "ORDER BY e.weight DESC LIMIT ?", (file["id"], limit))]
        return out, inc

    def cycles(self, repo: dict) -> List[dict]:
        files = {r["id"]: r["path"] for r in self.db.rows("SELECT id, path FROM files WHERE repo_id=?", (repo["id"],))}
        edges = [(r[0], r[1]) for r in self.db.rows("SELECT src, dst FROM edges WHERE repo_id=? AND kind='import'", (repo["id"],))]
        out = []
        for comp in strongly_connected(list(files), edges):
            loop = shortest_cycle(comp, edges)
            out.append({"size": len(comp), "files": sorted(files[i] for i in comp),
                        "cycle": [files[i] for i in loop] + ([files[loop[0]]] if loop else [])})
        out.sort(key=lambda c: (-c["size"], c["files"][0]))
        return out

    def hotspots(self, repo: dict, include_tests: bool = False) -> Tuple[List[dict], bool]:
        rows = [dict(r) for r in self.db.rows(
            "SELECT id, path, lang, lines, sloc, complexity, commits, churn, authors, rank FROM files WHERE repo_id=?",
            (repo["id"],))]
        if not include_tests:
            rows = [r for r in rows if not is_test(r["path"])]
        if not rows:
            return [], False
        has_history = any(r["commits"] for r in rows)
        for r in rows:
            r["cx"] = (r["complexity"] or 0) + (r["sloc"] or 0) / 25.0
        top_cx = max(r["cx"] for r in rows) or 1.0
        top_commits = max(r["commits"] or 0 for r in rows) or 1
        top_sloc = max(r["sloc"] or 0 for r in rows) or 1
        for r in rows:
            if has_history:
                r["score"] = round(100 * math.sqrt(((r["commits"] or 0) / top_commits) * (r["cx"] / top_cx)), 1)
            else:
                r["score"] = round(100 * math.sqrt(((r["sloc"] or 0) / top_sloc) * (r["cx"] / top_cx)), 1)
        rows.sort(key=lambda r: (-r["score"], -(r["churn"] or 0), r["path"]))
        return [r for r in rows if r["score"] > 0], has_history

    def dead_code(self, repo: dict, prefix: str = "", include_tests: bool = False) -> List[dict]:
        rid = repo["id"]
        used = {r[0] for r in self.db.rows("SELECT DISTINCT r.name FROM refs r JOIN files f ON f.id=r.file_id WHERE f.repo_id=?",
                                           (rid,))}
        marks = ",".join("?" * len(DEAD_KINDS))
        rows = self.db.rows(f"SELECT s.*, f.path, f.lang FROM symbols s JOIN files f ON f.id=s.file_id "
                            f"WHERE f.repo_id=? AND s.kind IN ({marks}) ORDER BY f.path, s.line", (rid,) + DEAD_KINDS)
        prefix = prefix.strip().replace("\\", "/").strip("/")
        out = []
        for r in rows:
            r = dict(r)
            name = norm(r["name"])
            if name in used or r["name"] in ENTRY_NAMES or name in ENTRY_NAMES or len(name) < 2 or name in KEYWORDS:
                continue
            if r["name"].startswith("__") and r["name"].endswith("__"):
                continue
            if prefix and not (r["path"] == prefix or r["path"].startswith(prefix + "/")):
                continue
            if is_test(r["path"]) and not include_tests:
                continue
            if re.match(r"(test|Test|Benchmark|Example|Fuzz)", r["name"]):
                continue
            flags = r["flags"] or ""
            if r["kind"] in ("method",) or FRAMEWORK_DECORATORS.search(flags) or flags.startswith("trait:"):
                confidence, why = "low", "a method: may be called through an interface, a framework or by name"
                if FRAMEWORK_DECORATORS.search(flags):
                    why = f"decorated ({flags.split()[0]}): a framework may call it"
            elif r["exported"]:
                confidence, why = "medium", "public: code outside this repository may use it"
            else:
                confidence, why = "high", "private and never named anywhere else"
            r["confidence"], r["why"] = confidence, why
            out.append(r)
        order = {"high": 0, "medium": 1, "low": 2}
        out.sort(key=lambda r: (order[r["confidence"]], r["path"], r["line"]))
        return out

    def stats(self, repo: dict) -> dict:
        rid = repo["id"]
        langs = [dict(r) for r in self.db.rows(
            "SELECT f.lang, COUNT(*) AS files, SUM(f.lines) AS lines, SUM(f.sloc) AS sloc, SUM(f.complexity) AS complexity, "
            "(SELECT COUNT(*) FROM symbols s JOIN files g ON g.id=s.file_id WHERE g.repo_id=? AND g.lang=f.lang) AS symbols "
            "FROM files f WHERE f.repo_id=? GROUP BY f.lang ORDER BY SUM(f.lines) DESC", (rid, rid))]
        biggest = [dict(r) for r in self.db.rows(
            "SELECT path, lang, lines, sloc, complexity FROM files WHERE repo_id=? ORDER BY lines DESC LIMIT 10", (rid,))]
        central = [dict(r) for r in self.db.rows(
            "SELECT path, lang, lines, rank FROM files WHERE repo_id=? ORDER BY rank DESC LIMIT 10", (rid,))]
        imported = [dict(r) for r in self.db.rows(
            "SELECT f.path, COUNT(DISTINCT e.src) AS importers FROM edges e JOIN files f ON f.id=e.dst "
            "WHERE e.repo_id=? AND e.kind='import' GROUP BY e.dst ORDER BY importers DESC LIMIT 10", (rid,))]
        kinds = [dict(r) for r in self.db.rows(
            "SELECT s.kind, COUNT(*) AS n FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.repo_id=? "
            "GROUP BY s.kind ORDER BY n DESC", (rid,))]
        folders: Dict[str, Dict[str, int]] = defaultdict(lambda: {"files": 0, "lines": 0})
        for r in self.db.rows("SELECT path, lines FROM files WHERE repo_id=?", (rid,)):
            top = r["path"].split("/")[0] if "/" in r["path"] else "(top level)"
            folders[top]["files"] += 1
            folders[top]["lines"] += r["lines"] or 0
        edges = {r[0]: r[1] for r in self.db.rows("SELECT kind, COUNT(*) FROM edges WHERE repo_id=? GROUP BY kind", (rid,))}
        unresolved = self.db.value("SELECT COUNT(*) FROM imports i JOIN files f ON f.id=i.file_id WHERE f.repo_id=? AND i.local=1 "
                                   "AND COALESCE(i.targets, '')=''", (rid,), 0)
        return {
            "repo": repo, "languages": langs, "biggest": biggest, "central": central, "imported": imported, "kinds": kinds,
            "folders": sorted(({"folder": k, **v} for k, v in folders.items()), key=lambda f: -f["lines"])[:12],
            "edges": edges, "unresolved_local": unresolved,
            "totals": {"files": sum(l["files"] for l in langs), "lines": sum(l["lines"] or 0 for l in langs),
                       "sloc": sum(l["sloc"] or 0 for l in langs), "symbols": sum(l["symbols"] for l in langs)},
        }

    def graph(self, repo: dict, max_edges: int = 40000) -> dict:
        rid = repo["id"]
        files = [dict(r) for r in self.db.rows(
            "SELECT id, path, lang, lines, rank, commits, complexity FROM files WHERE repo_id=? ORDER BY path", (rid,))]
        index = {f["id"]: i for i, f in enumerate(files)}
        imports = self.db.rows("SELECT src, dst, weight FROM edges WHERE repo_id=? AND kind='import'", (rid,))
        refs = self.db.rows("SELECT src, dst, weight FROM edges WHERE repo_id=? AND kind='ref' ORDER BY weight DESC LIMIT ?",
                            (rid, max(0, max_edges - len(imports))))
        edges = [[index[r[0]], index[r[1]], 0, round(r[2], 3)] for r in imports[:max_edges]]
        edges += [[index[r[0]], index[r[1]], 1, round(r[2], 3)] for r in refs]
        top = max((f["rank"] or 0) for f in files) if files else 1.0
        nodes = [{"path": f["path"], "lang": f["lang"], "lines": f["lines"], "rank": round((f["rank"] or 0) / (top or 1), 5),
                  "commits": f["commits"], "complexity": f["complexity"],
                  "group": f["path"].split("/")[0] if "/" in f["path"] else "(top level)"} for f in files]
        return {"repo": {"name": repo["name"], "root": repo["root"], "id": rid}, "nodes": nodes, "edges": edges}

    def search(self, repo: dict, q: str, limit: int = 12) -> dict:
        q = q.strip()
        if not q:
            return {"files": [], "symbols": []}
        files = [dict(r) for r in self.db.rows(
            "SELECT path, lang, rank FROM files WHERE repo_id=? AND path LIKE ? ORDER BY rank DESC LIMIT ?",
            (repo["id"], f"%{q}%", limit))]
        symbols, _ = self.find_symbols(repo, q, limit=limit)
        return {"files": files, "symbols": [{k: s[k] for k in ("name", "kind", "path", "line", "signature", "parent")}
                                            for s in symbols]}
