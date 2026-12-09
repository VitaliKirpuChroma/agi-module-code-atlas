"""Parsers for Python (the real ast, with a regex fallback for files it cannot read) and Ruby (keywords and indentation)."""

import ast
import re
from typing import List, Optional, Tuple

from ..model import Import, Parsed, Symbol
from .engine import Source

PY_BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.With, ast.AsyncWith,
               ast.Assert, ast.comprehension)


def _unparse(node: Optional[ast.AST]) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _first_doc(node: ast.AST) -> str:
    try:
        doc = ast.get_docstring(node, clean=True) or ""
    except Exception:
        return ""
    for line in doc.splitlines():
        if line.strip():
            return line.strip()[:120]
    return ""


def _clip(text: str, limit: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _py_def(node: ast.AST) -> str:
    if isinstance(node, ast.ClassDef):
        bases = [_unparse(b) for b in node.bases] + [_unparse(k) for k in node.keywords]
        return _clip(f"class {node.name}" + (f"({', '.join(bases)})" if bases else ""))
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    ret = _unparse(node.returns)
    return _clip(f"{prefix} {node.name}({_unparse(node.args)})" + (f" -> {ret}" if ret else ""))


def parse_python(text: str, lang: str = "python") -> Parsed:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return parse_python_loose(text)
    out = Parsed()
    exports: Optional[List[str]] = None

    def visit_body(body: List[ast.stmt], parent: str) -> None:
        nonlocal exports
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                kind = "class" if isinstance(node, ast.ClassDef) else ("method" if parent else "function")
                flags = []
                for d in node.decorator_list:
                    flags.append("@" + _unparse(d).split("(")[0])
                out.symbols.append(Symbol(
                    name=node.name, kind=kind, line=node.lineno, end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
                    signature=_py_def(node), parent=parent, doc=_first_doc(node),
                    exported=not node.name.startswith("_") or (node.name.startswith("__") and node.name.endswith("__")),
                    flags=" ".join(flags)))
                if isinstance(node, ast.ClassDef):
                    visit_body(node.body, node.name)
            elif not parent and isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name):
                        if t.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                            exports = [e.value for e in node.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                        if t.id.isupper() or t.id[:1].isupper():
                            seg = ast.get_source_segment(text, node) or t.id
                            out.symbols.append(Symbol(name=t.id, kind="var", line=node.lineno, end_line=node.lineno,
                                                      signature=_clip(seg.split("\n")[0], 100), exported=not t.id.startswith("_")))
            elif isinstance(node, (ast.If, ast.Try)) and not parent:
                visit_body(node.body, parent)
                for extra in getattr(node, "orelse", []) or []:
                    if isinstance(extra, ast.stmt):
                        visit_body([extra], parent)
                for handler in getattr(node, "handlers", []) or []:
                    visit_body(handler.body, parent)

    visit_body(tree.body, "")
    if exports is not None:
        allowed = set(exports)
        for s in out.symbols:
            if not s.parent:
                s.exported = s.name in allowed
    complexity = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.imports.append(Import(alias.name, node.lineno, local=False))
        elif isinstance(node, ast.ImportFrom):
            spec = "." * (node.level or 0) + (node.module or "")
            names = [a.name for a in node.names if a.name != "*"]
            out.imports.append(Import(spec, node.lineno, names=names, local=bool(node.level)))
            for name in names:
                out.use(name, node.lineno)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            out.use(node.id, node.lineno)
        elif isinstance(node, ast.Attribute):
            out.use(node.attr, node.lineno)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier() and len(node.value) > 2:
            out.use(node.value, node.lineno)
        if isinstance(node, PY_BRANCHES):
            complexity += 1
        elif isinstance(node, ast.BoolOp):
            complexity += len(node.values) - 1
        elif hasattr(ast, "match_case") and isinstance(node, ast.match_case):
            complexity += 1
    out.complexity = complexity
    out.sloc = sum(1 for line in text.splitlines() if line.strip() and not line.strip().startswith("#"))
    return out


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _python_end(lines: List[str], index: int) -> int:
    base = _indent(lines[index])
    last = index
    for j in range(index + 1, len(lines)):
        if not lines[j].strip():
            continue
        if _indent(lines[j]) <= base:
            break
        last = j
    return last + 1


PY_LOOSE = re.compile(r"^([ \t]*)(?:async[ \t]+)?(def|class)[ \t]+(\w+)", re.M)


def parse_python_loose(text: str) -> Parsed:
    src, out = Source(text, "python"), Parsed()
    lines = text.split("\n")
    stack: List[Tuple[int, str]] = []
    for m in PY_LOOSE.finditer(src.code):
        line = src.line(m.start())
        indent = len(m.group(1).expandtabs(4))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else ""
        kind = "class" if m.group(2) == "class" else ("method" if parent else "function")
        out.symbols.append(Symbol(m.group(3), kind, line, _python_end(lines, line - 1), _clip(lines[line - 1].strip().rstrip(":")),
                                  parent, "", not m.group(3).startswith("_")))
        if kind == "class":
            stack.append((indent, m.group(3)))
    for m in re.finditer(r"^[ \t]*import[ \t]+([\w.]+)", src.code, re.M):
        out.imports.append(Import(m.group(1), src.line(m.start())))
    for m in re.finditer(r"^[ \t]*from[ \t]+(\.*[\w.]*)[ \t]+import[ \t]+\(?([\w, \t]+)", src.code, re.M):
        names = [n.strip().split(" ")[0] for n in m.group(2).split(",") if n.strip()]
        out.imports.append(Import(m.group(1), src.line(m.start()), names=names))
    return src.finish(out)


RB_SCOPE = re.compile(r"^([ \t]*)(class|module)[ \t]+([A-Z][\w:]*)(?:[ \t]*<[ \t]*([\w:]+))?", re.M)
RB_DEF = re.compile(r"^([ \t]*)def[ \t]+(self\.)?([A-Za-z_][\w]*[?!=]?|\[\]=?|[+\-*/%<>=!~^&|]+)", re.M)
RB_REQ = re.compile(r"^[ \t]*(require_relative|require|load|autoload[ \t]*:?\w+[ \t]*,)[ \t]*\(?[ \t]*['\"]([^'\"]+)['\"]", re.M)
RB_PRIVATE = re.compile(r"^([ \t]*)(private|protected)[ \t]*$", re.M)


def _ruby_end(lines: List[str], index: int) -> int:
    line = lines[index]
    if re.search(r"\bend\b[ \t]*$", line) and not re.match(r"^[ \t]*(class|module)\b", line) or re.search(r"\bdef\b[^=]*\)?[ \t]*=[ \t]*\S", line):
        return index + 1
    base = _indent(line)
    for j in range(index + 1, len(lines)):
        s = lines[j]
        if s.strip() and _indent(s) <= base:
            return j + 1 if re.match(r"[ \t]*end\b", s) else j
    return len(lines)


def parse_ruby(text: str, lang: str = "ruby") -> Parsed:
    src, out = Source(text, lang), Parsed()
    lines = text.split("\n")
    scopes: List[Tuple[int, int, int, str]] = []
    for m in RB_SCOPE.finditer(src.code):
        line = src.line(m.start())
        end = _ruby_end(lines, line - 1)
        parent = ""
        for s in scopes:
            if s[0] < line <= s[1]:
                parent = s[3]
        scopes.append((line, end, len(m.group(1)), m.group(3)))
        out.symbols.append(Symbol(m.group(3), m.group(2), line, end, _clip(lines[line - 1].strip()), parent,
                                  src.doc(line), True))
    privates = [(src.line(m.start()), len(m.group(1))) for m in RB_PRIVATE.finditer(src.code)]
    for m in RB_DEF.finditer(src.code):
        line = src.line(m.start())
        indent = len(m.group(1))
        owner = None
        for s in scopes:
            if s[0] < line <= s[1] and (owner is None or s[0] > owner[0]):
                owner = s
        parent = owner[3] if owner else ""
        hidden = any(owner and owner[0] < p[0] < line and p[1] == indent for p in privates)
        kind = "method" if parent else "function"
        out.symbols.append(Symbol(m.group(3), kind, line, _ruby_end(lines, line - 1), _clip(lines[line - 1].strip()),
                                  parent, src.doc(line), not hidden and not m.group(3).startswith("_"),
                                  "self" if m.group(2) else ""))
    for m in RB_REQ.finditer(src.plain):
        rel = m.group(1) == "require_relative"
        out.imports.append(Import(("./" if rel and not m.group(2).startswith(".") else "") + m.group(2),
                                  src.line(m.start()), local=rel))
    out.symbols.sort(key=lambda s: s.line)
    return src.finish(out)
