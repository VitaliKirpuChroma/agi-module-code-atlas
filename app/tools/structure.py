"""show_dependencies, find_hotspots, find_dead_code and get_stats: how files depend on each other, where the risk is, what is unused, and the repository in numbers."""

from typing import Any

from kit import Context, Result, Tool, ToolError, boolean, integer, obj, string
from kit.text import ago, clip, lines, more, percent, plural, table

from ..service import Service
from .indexing import REPO


class ShowDependencies(Tool):
    name = "show_dependencies"
    title = "Dependencies of a file"
    description = ("Show what a file imports (resolved to repository files, or external) and which files import it, plus "
                   "the files it is most linked with by name. With mode=cycles: every import cycle in the repository "
                   "(or those through path), each with one concrete loop.")
    input_schema = obj({
        "path": string("The file, relative to the repository. Optional with mode=cycles.", default=""),
        "mode": string("file: one file's imports and importers; cycles: import cycles.", enum=["file", "cycles"],
                       default="file"),
        "repo": REPO,
        "limit": integer("How many importers or cycles to show.", minimum=1, maximum=200, default=40),
    })
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        atlas = self.s.atlas
        repo = atlas.repo(args.get("repo", ""))
        if args["mode"] == "cycles":
            return self._cycles(repo, args)
        if not args["path"]:
            raise ToolError("Give path (the file), or set mode to cycles.")
        f = atlas.file(repo, args["path"])
        imports = atlas.imports_of(f)
        importers = atlas.importers(f)
        out_refs, in_refs = atlas.ref_neighbours(f, 6)
        inside = [{"line": i["line"], "import": clip(i["spec"], 60), "file": ", ".join(i["targets"][:3])
                   + (f" +{len(i['targets']) - 3}" if len(i["targets"]) > 3 else "")} for i in imports if i["targets"]]
        external = sorted({i["spec"] for i in imports if not i["targets"]})
        text = lines(
            f"{f['path']}: imports {len(inside)} repository files and {len(external)} external modules; "
            f"imported by {plural(len(importers), 'file')}.",
            "Imports in the repository:\n" + table(inside, ["line", "import", "file"]) if inside else "Imports no repository files.",
            ("External: " + ", ".join(clip(e, 50) for e in external[:30]) + (" …" if len(external) > 30 else "")) if external else "",
            ("Imported by:\n" + table(importers[:args["limit"]], ["path", ("spec", "as")])) if importers else "Imported by no file.",
            more(min(len(importers), args["limit"]), len(importers), 0, "importers"),
            ("Uses names from: " + ", ".join(r["path"] for r in out_refs)) if out_refs else "",
            ("Its names are used by: " + ", ".join(r["path"] for r in in_refs)) if in_refs else "")
        return Result(text, data={"imports": imports, "importers": importers})

    def _cycles(self, repo: dict, args: dict) -> Result:
        cycles = self.s.atlas.cycles(repo)
        if args["path"]:
            f = self.s.atlas.file(repo, args["path"])
            cycles = [c for c in cycles if f["path"] in c["files"]]
        if not cycles:
            where = f" through {args['path']}" if args["path"] else ""
            return Result(f"No import cycles{where} in {repo['name']}.", data={"cycles": []})
        shown = cycles[:args["limit"]]
        parts = [f"{plural(len(cycles), 'import cycle')} in {repo['name']} (groups of files that import each other):"]
        for n, c in enumerate(shown, start=1):
            loop = " → ".join(c["cycle"])
            others = c["size"] - max(0, len(c["cycle"]) - 1)
            parts.append(f"{n}. {c['size']} files. Loop: {loop}" + (f" (and {others} more files in the group)" if others > 0 else ""))
        parts.append(more(len(shown), len(cycles), 0, "cycles"))
        parts.append("Break a cycle by moving the shared part into its own file, or importing inside the function that needs it.")
        return Result(lines(*parts), data={"cycles": shown})


class FindHotspots(Tool):
    name = "find_hotspots"
    title = "Find hotspots"
    description = ("Find the riskiest files: those that change most often in git history and are also big and complex "
                   "(churn × complexity; size × complexity without git). Gives back a ranked table with commits, lines "
                   "changed, authors, lines and a 0-100 score. Good places to refactor or test first.")
    input_schema = obj({
        "repo": REPO,
        "include_tests": boolean("Count test files too.", default=False),
        "limit": integer("How many to show.", minimum=1, maximum=200, default=15),
        "offset": integer("Skip this many, for the next page.", minimum=0, default=0),
    })
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        repo = self.s.atlas.repo(args.get("repo", ""))
        rows, history = self.s.atlas.hotspots(repo, args["include_tests"])
        if not rows:
            raise ToolError(f"No files to rank in {repo['name']}.")
        page = rows[args["offset"]:args["offset"] + args["limit"]]
        how = (f"churn over the last {repo['churn_days']} days × complexity" if history else
               "size × complexity (no git history found)")
        cols = ["score", "path", "commits", ("churn", "lines changed"), "authors", "lines", "complexity"] if history else \
               ["score", "path", "lines", "complexity"]
        text = lines(f"Hotspots in {repo['name']}, by {how}:", table(page, cols),
                     more(len(page), len(rows), args["offset"], "files"),
                     "Next: show_outline on the top file to see what to split.")
        return Result(text, data={"history": history, "files": [{k: r[k] for k in ("path", "score", "commits", "churn", "authors",
                                                                                  "lines", "complexity")} for r in page]})


class FindDeadCode(Tool):
    name = "find_dead_code"
    title = "Find dead code"
    description = ("Find functions, classes and types whose name is never used anywhere else in the repository, with a "
                   "confidence for each (high: private and unused; medium: public, may be used from outside; low: methods "
                   "or framework-decorated). Name-based: confirm before deleting.")
    input_schema = obj({
        "repo": REPO,
        "path": string("Only under this folder or file, like src/utils.", default=""),
        "confidence": string("The lowest confidence to list.", enum=["high", "medium", "low"], default="medium"),
        "include_tests": boolean("Look in test files too.", default=False),
        "limit": integer("How many to show.", minimum=1, maximum=300, default=40),
        "offset": integer("Skip this many, for the next page.", minimum=0, default=0),
    })
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        repo = self.s.atlas.repo(args.get("repo", ""))
        levels = {"high": ("high",), "medium": ("high", "medium"), "low": ("high", "medium", "low")}[args["confidence"]]
        rows = [r for r in self.s.atlas.dead_code(repo, args["path"], args["include_tests"]) if r["confidence"] in levels]
        if not rows:
            return Result(f"No unused symbols at {args['confidence']} confidence or better in {repo['name']}"
                          + (f" under {args['path']}" if args["path"] else "") + ".", data={"symbols": []})
        page = rows[args["offset"]:args["offset"] + args["limit"]]
        counts = {c: sum(1 for r in rows if r["confidence"] == c) for c in levels}
        table_rows = [{"confidence": r["confidence"], "at": f"{r['path']}:{r['line']}", "kind": r["kind"],
                       "name": (r["parent"] + "." if r["parent"] else "") + r["name"], "why": r["why"]} for r in page]
        text = lines(f"{plural(len(rows), 'possibly unused symbol')} in {repo['name']} ("
                     + ", ".join(f"{v} {k}" for k, v in counts.items()) + "). Name-based: reflection, string lookups and "
                     "other repositories are not seen, so check with find_references before deleting.",
                     table(table_rows, ["confidence", ("at", "file:line"), "kind", "name", "why"]),
                     more(len(page), len(rows), args["offset"], "symbols"))
        return Result(text, data={"symbols": table_rows, "total": len(rows)})


class GetStats(Tool):
    name = "get_stats"
    title = "Repository stats"
    description = ("Get a repository in numbers: languages with files, lines, code lines and symbols; the biggest files; "
                   "the most central and most imported files; the folders; and when it was indexed. Also lists the other "
                   "indexed repositories.")
    input_schema = obj({"repo": REPO})
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        atlas = self.s.atlas
        repo = atlas.repo(args.get("repo", ""))
        st = atlas.stats(repo)
        t = st["totals"]
        langs = [{"language": l["lang"], "files": l["files"], "lines": l["lines"], "code": l["sloc"], "symbols": l["symbols"],
                  "share": percent(l["lines"] or 0, t["lines"])} for l in st["languages"]]
        others = [r for r in atlas.repos() if r["id"] != repo["id"]]
        text = lines(
            f"{repo['name']} ({repo['root']}): {plural(t['files'], 'file')}, {t['lines']:,} lines ({t['sloc']:,} code), "
            f"{plural(t['symbols'], 'symbol')}; indexed {ago(repo['indexed_at'])}.",
            table(langs, ["language", "files", "lines", "code", "symbols", "share"]),
            "Biggest files:\n" + table(st["biggest"][:8], ["path", "lines", "complexity"]),
            "Most central (PageRank): " + ", ".join(c["path"] for c in st["central"][:8]),
            ("Most imported: " + ", ".join(f"{c['path']} ({c['importers']})" for c in st["imported"][:8])) if st["imported"] else "",
            "Folders: " + ", ".join(f"{f['folder']} {f['files']}" for f in st["folders"][:10]),
            f"Links: {st['edges'].get('import', 0):,} import, {st['edges'].get('ref', 0):,} by name; "
            f"{plural(repo['cycles'], 'import cycle')}; {st['unresolved_local']} local imports not matched to a file.",
            ("Other indexed repositories: " + ", ".join(f"{r['name']} ({r['root']})" for r in others[:8])) if others else "")
        return Result(text, data={"totals": t, "languages": langs, "biggest": st["biggest"], "central": st["central"]})
