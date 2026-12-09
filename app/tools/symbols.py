"""find_symbol, show_outline and find_references: jump to code by name, see a file's shape, and see where a name is used."""

from typing import Any

from kit import Context, Result, Tool, ToolError, integer, obj, string
from kit.text import clip, lines, more, plural, table

from ..service import Service
from .indexing import REPO

KINDS = ["function", "method", "class", "struct", "interface", "trait", "enum", "type", "impl", "var", "const", "macro",
         "constructor", "module", "object", "record", "namespace"]


class FindSymbol(Tool):
    name = "find_symbol"
    title = "Find a symbol"
    description = ("Find classes, functions, methods and types by name, fuzzily (UserSvc finds UserService; Store.get finds "
                   "the get method of Store). Gives back file:line and the signature of each match, best first.")
    input_schema = obj({
        "query": string("The name or part of it, like parse_config, UserService or Store.get."),
        "kind": string("Only this kind of symbol.", enum=KINDS),
        "repo": REPO,
        "limit": integer("How many to show.", minimum=1, maximum=100, default=20),
        "offset": integer("Skip this many, for the next page.", minimum=0, default=0),
    }, required=["query"])
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        repo = self.s.atlas.repo(args.get("repo", ""))
        found, total = self.s.atlas.find_symbols(repo, args["query"], args.get("kind", ""), args["limit"], args["offset"])
        if not found:
            raise ToolError(f"No symbol like '{args['query']}' in {repo['name']}. Try a shorter part of the name, or "
                            "find_references to search every use of a word.")
        rows = [{"at": f"{r['path']}:{r['line']}", "kind": r["kind"],
                 "name": (r["parent"] + "." if r["parent"] else "") + r["name"], "sig": clip(r["signature"], 110)}
                for r in found]
        text = lines(f"{plural(total, 'match', 'matches')} for '{args['query']}' in {repo['name']}:",
                     table(rows, [("at", "file:line"), "kind", "name", ("sig", "signature")]),
                     more(len(found), total, args["offset"], "matches"),
                     "Next: show_outline with the file, or find_references with the name.")
        return Result(text, data={"total": total, "matches": [{k: r[k] for k in ("path", "line", "end_line", "kind", "name",
                                                                                  "parent", "signature")} for r in found]})


class ShowOutline(Tool):
    name = "show_outline"
    title = "Outline of a file"
    description = ("Show a file's outline without reading it: its classes, functions and methods with line ranges, "
                   "signatures and first doc line, plus its size, rank and imports. Use it before opening a big file.")
    input_schema = obj({
        "path": string("The file, as the other tools list it (relative to the repository), like src/app/server.py."),
        "repo": REPO,
    }, required=["path"])
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        repo = self.s.atlas.repo(args.get("repo", ""))
        f = self.s.atlas.file(repo, args["path"])
        syms = self.s.atlas.outline(f)
        imports = self.s.atlas.imports_of(f)
        names = {s["name"] for s in syms if s["kind"] not in ("function", "method", "var", "const", "macro")}
        out = []
        for s in syms:
            indent = "  " if s["parent"] and s["parent"] in names else ""
            span = f"{s['line']}" + (f"-{s['end_line']}" if s["end_line"] and s["end_line"] != s["line"] else "")
            doc = f"  # {clip(s['doc'], 70)}" if s["doc"] else ""
            out.append(f"{span:>9}  {indent}{clip(s['signature'] or s['kind'] + ' ' + s['name'], 120)}{doc}")
        local = [i for i in imports if i["targets"]]
        head = (f"{f['path']} ({f['lang']}, {f['lines']} lines, complexity {f['complexity']}, "
                f"{plural(len(syms), 'symbol')}, imports {len(imports)} of which {len(local)} in the repo)")
        text = lines(head, "\n".join(out) if out else "  (no symbols found)",
                     ("Imports in the repo: " + ", ".join(sorted({t for i in local for t in i["targets"]})[:15])) if local else "",
                     "Next: read the lines you need, or show_dependencies for who uses this file.")
        return Result(text, data={"path": f["path"], "symbols": [{k: s[k] for k in ("name", "kind", "line", "end_line",
                                                                                    "signature", "parent", "doc")} for s in syms]})


class FindReferences(Tool):
    name = "find_references"
    title = "Find references"
    description = ("Find where a name is used across the repository, by name (not by type, so same-named things in other "
                   "classes show too): each file with its count and line numbers, plus where the name is defined.")
    input_schema = obj({
        "name": string("The identifier, like save_user or UserService (Store.get looks for get)."),
        "repo": REPO,
        "limit": integer("How many files to show.", minimum=1, maximum=200, default=30),
        "offset": integer("Skip this many files, for the next page.", minimum=0, default=0),
    }, required=["name"])
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        repo = self.s.atlas.repo(args.get("repo", ""))
        uses, defs = self.s.atlas.references(repo, args["name"])
        if not uses and not defs:
            raise ToolError(f"'{args['name']}' is not used or defined anywhere in {repo['name']} (by name). "
                            "Check the spelling, or find_symbol for similar names.")
        page = uses[args["offset"]:args["offset"] + args["limit"]]
        total_uses = sum(u["count"] for u in uses)
        rows = [{"path": u["path"], "count": u["count"], "lines": u["lines"] + (" …" if u["count"] > 12 else "")} for u in page]
        defined = ", ".join(f"{d['path']}:{d['line']} ({d['kind']})" for d in defs[:8]) or "not in this repository"
        text = lines(f"'{args['name']}': {plural(total_uses, 'use')} in {plural(len(uses), 'file')} of {repo['name']} "
                     "(matched by name, best effort).",
                     f"Defined at: {defined}",
                     table(rows, ["path", "count", "lines"]) if rows else "No uses found: it may be unused (see find_dead_code).",
                     more(len(page), len(uses), args["offset"], "files"))
        return Result(text, data={"uses": page, "definitions": [{k: d[k] for k in ("path", "line", "kind")} for d in defs]})
