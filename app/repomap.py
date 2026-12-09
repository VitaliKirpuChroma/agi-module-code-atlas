"""The repo map for agents: the most important files (PageRank, optionally around focus files or symbols) with their key signatures and elided bodies, packed into a token budget."""

import math
from collections import defaultdict
from typing import Dict, List, Optional, Sequence, Tuple

from kit import ToolError

from .atlas import Atlas
from .graph import pagerank
from .langs import is_test

SKIP_KINDS = ("namespace",)


def tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def _line(sym: dict, depth: int) -> str:
    sig = sym["signature"] or f"{sym['kind']} {sym['name']}"
    return "  " * (depth + 1) + sig


class RepoMap:
    def __init__(self, atlas: Atlas):
        self.atlas = atlas
        self.db = atlas.db

    def _ranks(self, repo: dict, focus: Sequence[str]) -> Tuple[Dict[int, float], List[str]]:
        rows = self.db.rows("SELECT id, path, rank FROM files WHERE repo_id=?", (repo["id"],))
        if not focus:
            return {r["id"]: r["rank"] or 0 for r in rows}, []
        personal: Dict[int, float] = {}
        named: List[str] = []
        for item in focus:
            item = item.strip()
            if not item:
                continue
            try:
                f = self.atlas.file(repo, item)
                personal[f["id"]] = 1.0
                named.append(f["path"])
                continue
            except ToolError:
                pass
            hits = self.db.rows("SELECT DISTINCT s.file_id, f.path FROM symbols s JOIN files f ON f.id=s.file_id "
                                "WHERE f.repo_id=? AND s.name=? LIMIT 10", (repo["id"], item.split(".")[-1]))
            for h in hits:
                personal[h[0]] = personal.get(h[0], 0) + 1.0 / len(hits)
                named.append(h[1])
        if not personal:
            raise ToolError(f"None of {', '.join(focus)} is a file or a symbol in {repo['name']}. "
                            "Give paths (as get_repo_map lists them) or symbol names.")
        weights: Dict[Tuple[int, int], float] = defaultdict(float)
        for e in self.db.rows("SELECT src, dst, kind, weight FROM edges WHERE repo_id=?", (repo["id"],)):
            weights[(e["src"], e["dst"])] += e["weight"] * (2.0 if e["kind"] == "import" else 1.0)
            weights[(e["dst"], e["src"])] += e["weight"] * 0.3
        ranks = pagerank([r["id"] for r in rows], [(s, d, w) for (s, d), w in weights.items()], personal=personal)
        return ranks, list(dict.fromkeys(named))

    def build(self, repo: dict, budget: int, focus: Sequence[str] = (), include_tests: bool = False,
              prefix: str = "") -> Tuple[str, dict]:
        ranks, focus_files = self._ranks(repo, focus)
        files = [dict(r) for r in self.db.rows("SELECT id, path, lang, lines FROM files WHERE repo_id=?", (repo["id"],))]
        prefix = prefix.strip().replace("\\", "/").strip("/")
        files = [f for f in files if (include_tests or not is_test(f["path"]) or f["path"] in focus_files)
                 and (not prefix or f["path"].startswith(prefix + "/") or f["path"] == prefix)]
        for f in files:
            f["score"] = ranks.get(f["id"], 0.0)
        files.sort(key=lambda f: (-f["score"], f["path"]))
        usage = {r[0]: r[1] for r in self.db.rows(
            "SELECT r.name, COUNT(DISTINCT r.file_id) FROM refs r JOIN files f ON f.id=r.file_id WHERE f.repo_id=? "
            "GROUP BY r.name", (repo["id"],))}
        symbols: Dict[int, List[dict]] = defaultdict(list)
        for s in self.db.rows("SELECT s.file_id, s.name, s.kind, s.line, s.signature, s.parent, s.exported FROM symbols s "
                              "JOIN files f ON f.id=s.file_id WHERE f.repo_id=? ORDER BY s.line", (repo["id"],)):
            if s["kind"] not in SKIP_KINDS:
                symbols[s["file_id"]].append(dict(s))
        title = f"Repo map of {repo['name']} ({repo['root']}), most important files first (PageRank over imports and references)"
        if focus_files:
            title += f", around {', '.join(focus_files[:5])}"
        footer_room = 40
        left = budget - tokens(title + "\n\n") - footer_room
        if left < 10:
            raise ToolError(f"A budget of {budget} tokens is too small for a map; use 256 or more.")
        blocks: List[str] = []
        shown: List[dict] = []
        misses = 0
        for f in files:
            if left < 8 or misses >= 25:
                break
            block = self._block(f, symbols.get(f["id"], []), usage, left)
            if block is None:
                misses += 1
                continue
            cost = tokens(block + "\n")
            blocks.append(block)
            shown.append({"path": f["path"], "score": f["score"], "symbols": block.count("\n")})
            left -= cost
        body = "\n".join(blocks)
        rest = len(files) - len(shown)
        footer = (f"⋮ {rest} more files. Raise budget, set focus, or call show_outline with a path." if rest > 0 else "")
        text = title + "\n\n" + body + ("\n" + footer if footer else "")
        while tokens(text) > budget and blocks:
            blocks.pop()
            shown.pop()
            rest = len(files) - len(shown)
            footer = f"⋮ {rest} more files. Raise budget, set focus, or call show_outline with a path."
            text = title + "\n\n" + "\n".join(blocks) + "\n" + footer
        data = {"files": shown, "total_files": len(files), "tokens": tokens(text), "budget": budget}
        return text, data

    def _block(self, f: dict, syms: List[dict], usage: Dict[str, int], left: int) -> Optional[str]:
        head = f"{f['path']}" + (f" ({f['lines']} lines)" if f["lines"] else "")
        if tokens(head + "\n") > left:
            return None
        if not syms:
            return head
        names = {s["name"] for s in syms if s["kind"] in ("class", "struct", "interface", "trait", "impl", "enum", "object",
                                                           "record", "module", "type")}
        depth = {}
        for s in syms:
            depth[id(s)] = 1 if s["parent"] and s["parent"] in names else 0

        def importance(s: dict) -> float:
            base = math.log1p(usage.get(s["name"], 0))
            base += 1.0 if s["exported"] else 0.0
            base += 1.5 if depth[id(s)] == 0 and s["kind"] in ("class", "struct", "interface", "trait", "enum", "impl") else 0
            base -= 0.5 if s["kind"] in ("var", "const", "macro") else 0
            return base
        order = sorted(syms, key=lambda s: (-importance(s), s["line"]))
        keep_n = min(len(order), 60)
        while keep_n > 0:
            chosen = set(id(s) for s in order[:keep_n])
            lines = [head]
            skipped = 0
            for s in syms:
                if id(s) in chosen:
                    if skipped:
                        lines.append("  ⋮")
                        skipped = 0
                    lines.append(_line(s, depth[id(s)]))
                else:
                    skipped += 1
            if skipped:
                lines.append("  ⋮")
            block = "\n".join(lines)
            if tokens(block + "\n") <= left:
                return block
            keep_n = keep_n // 2 if keep_n > 8 else keep_n - 1
        return head
