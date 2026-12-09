"""The shared machinery of the regex parsers: masked text, line numbers, brace matching, containers (classes, impls, namespaces) and the names a file uses."""

import bisect
import re
from typing import Dict, Iterable, List, Optional, Tuple

from ..model import Parsed, Symbol
from .mask import mask

IDENT = re.compile(r"(?<![\w$])[A-Za-z_$][\w$]*")
BRANCH = re.compile(r"\b(?:if|for|foreach|while|case|catch|except|elif|elsif|when|unless|until|rescue|guard)\b|&&|\|\||\?\?|\?(?=\s)")
STRING_NAME = re.compile(r"([\"'`])([A-Za-z_$][\w$]{2,})\1")
KEYWORDS = frozenset("""
and as assert async await break case catch class const continue def del do elif else elsif enum except export extends
false finally fn for foreach from func function goto if impl implements import in instanceof interface is lambda let mut
namespace nil none not null of or pass private protected pub public raise return self static struct super switch this
throw throws trait true try typeof use using var void while with yield fun val where undefined elseif endif endforeach
endwhile unless until then
""".split())


class Source:
    def __init__(self, text: str, lang: str):
        self.text = text
        self.lang = lang
        self.stop = {"kotlin": ";=\n", "go": ";\n"}.get(lang, ";")
        self.code, self.plain = mask(text, lang)
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.lines = text.split("\n")
        self._open: Dict[int, int] = {}
        self._pos: List[int] = []
        self._depth: List[int] = []
        stack: List[int] = []
        depth = 0
        for m in re.finditer(r"[{}]", self.code):
            pos = m.start()
            if m.group(0) == "{":
                stack.append(pos)
                depth += 1
            else:
                if stack:
                    self._open[stack.pop()] = pos
                depth = max(0, depth - 1)
            self._pos.append(pos)
            self._depth.append(depth)
        self.containers: List[Tuple[int, int, str, str]] = []

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)

    def depth(self, offset: int) -> int:
        i = bisect.bisect_left(self._pos, offset) - 1
        return self._depth[i] if i >= 0 else 0

    def body(self, offset: int, stop: str = "") -> Optional[Tuple[int, int]]:
        stop = stop or self.stop
        n = len(self.code)
        i = offset
        parens = 0
        newlines = 0
        while i < n:
            ch = self.code[i]
            if ch == "\n":
                newlines += 1
                if newlines > 12 or ("\n" in stop and parens == 0):
                    return None
            elif ch in "([":
                parens += 1
            elif ch in ")]":
                parens = max(0, parens - 1)
            elif ch == "{":
                close = self._open.get(i)
                if parens == 0:
                    return (i, close if close is not None else n - 1)
                if close is not None:
                    i = close
            elif ch in stop and parens == 0:
                return None
            elif ch == "}" and parens == 0:
                return None
            i += 1
        return None

    def enclosing(self, offset: int) -> List[Tuple[int, int, str, str]]:
        return [c for c in self.containers if c[0] < offset <= c[1]]

    def at_container_level(self, offset: int) -> bool:
        return self.depth(offset) == len(self.enclosing(offset))

    def parent(self, offset: int, kinds: Iterable[str] = ()) -> str:
        best = None
        for c in self.containers:
            if c[0] < offset <= c[1] and (not kinds or c[3] in kinds) and (best is None or c[0] > best[0]):
                best = c
        return best[2] if best else ""

    def signature(self, offset: int, end: Optional[int] = None) -> str:
        start = self.starts[self.line(offset) - 1]
        if end is None:
            found = self.body(offset)
            if found:
                end = found[0]
            else:
                semi = self.code.find(";", offset)
                eol = self.code.find("\n", offset)
                eol = len(self.code) if eol < 0 else eol
                end = semi if 0 <= semi < eol else eol
        end = min(end, start + 400, len(self.text))
        piece = "\n".join(self.text[start:end].split("\n")[:4])
        sig = " ".join(piece.split()).rstrip("{ =").strip()
        return sig if len(sig) <= 160 else sig[:159] + "…"

    def doc(self, line: int) -> str:
        i = line - 2
        while i >= 0 and re.match(r"\s*(@\w|#\[|\[[A-Z])", self.lines[i]):
            i -= 1
        found: List[str] = []
        marks = ("//", "*", "/*") + (("#",) if self.lang in ("python", "ruby", "php") else ())
        while i >= 0:
            s = self.lines[i].strip()
            if s.startswith(marks) and not s.startswith(("#[", "#!")):
                found.append(s)
                i -= 1
                continue
            break
        for s in reversed(found):
            t = re.sub(r"^(///?|/\*\*?|\*/?|#+)\s?", "", s).strip(" */")
            if t and not t.startswith("@"):
                return t[:120]
        return ""

    def symbol(self, out: Parsed, kind: str, name: str, offset: int, *, block: bool = True,
               parent: str = "", exported: bool = True, sig_end: Optional[int] = None) -> Symbol:
        line = self.line(offset)
        end_line = line
        if block:
            found = self.body(offset)
            if found:
                end_line = self.line(found[1])
        elif sig_end is None:
            eol = self.code.find("\n", offset)
            eol = len(self.code) if eol < 0 else eol
            semi = self.code.find(";", offset, eol)
            sig_end = semi if semi >= 0 else eol
        sym = Symbol(name=name, kind=kind, line=line, end_line=end_line, signature=self.signature(offset, sig_end),
                     parent=parent, doc=self.doc(line), exported=exported)
        out.symbols.append(sym)
        return sym

    def container(self, name: str, kind: str, offset: int) -> None:
        found = self.body(offset)
        if found:
            self.containers.append((found[0], found[1], name, kind))
            self.containers.sort()

    def finish(self, out: Parsed) -> Parsed:
        defs: Dict[Tuple[str, int], int] = {}
        for s in out.symbols:
            key = (re.sub(r"[^\w$]", "", s.name), s.line)
            defs[key] = defs.get(key, 0) + 1
        code_lines = self.code.split("\n")
        sloc = 0
        for number, text in enumerate(code_lines, start=1):
            if not text.strip():
                continue
            sloc += 1
            for m in IDENT.finditer(text):
                word = m.group(0)
                if len(word) < 2 or word in KEYWORDS:
                    continue
                key = (word, number)
                if defs.get(key):
                    defs[key] -= 1
                    continue
                out.use(word, number)
        for m in STRING_NAME.finditer(self.plain):
            out.use(m.group(2), self.line(m.start()))
        out.sloc = sloc
        out.complexity = len(BRANCH.findall(self.code))
        return out
