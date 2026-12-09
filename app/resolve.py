"""Turns an import as written (a relative path, a Python package, a Go module path, a tsconfig alias, a Java package…) into the repository files it names, best effort."""

import json
import posixpath
import re
from collections import defaultdict
from typing import Callable, Dict, Iterable, List, Optional, Set

from .model import Import

JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".d.ts", ".vue", ".svelte")
STRIP_EXT = re.compile(r"\.(py|pyi|js|jsx|mjs|cjs|ts|tsx|mts|cts|go|java|kt|kts|cs|rs|c|h|cc|cpp|cxx|hpp|hh|hxx|rb|php)$")


def _strip_json_comments(text: str) -> str:
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    return re.sub(r",(\s*[}\]])", r"\1", text)


class Resolver:
    def __init__(self, paths: Iterable[str], read: Callable[[str], Optional[str]] = lambda p: None,
                 packages: Optional[Dict[str, str]] = None):
        self.paths: Set[str] = set(paths)
        self.packages: Dict[str, List[str]] = defaultdict(list)
        for path, pkg in (packages or {}).items():
            if pkg:
                self.packages[pkg.replace("\\", ".")].append(path)
        self.by_dir: Dict[str, List[str]] = defaultdict(list)
        self.suffix: Dict[str, List[str]] = defaultdict(list)
        for p in sorted(self.paths):
            self.by_dir[posixpath.dirname(p)].append(p)
            stem = STRIP_EXT.sub("", p).lower()
            parts = stem.split("/")
            for i in range(len(parts)):
                self.suffix["/".join(parts[i:])].append(p)
        self.go_modules = self._go_modules(read)
        self.ts_paths = self._ts_paths(read)
        self.py_roots = self._py_roots()
        self.rust_roots = sorted({posixpath.dirname(p) for p in self.paths if posixpath.basename(p) in ("lib.rs", "main.rs")},
                                 key=len)

    def _go_modules(self, read) -> Dict[str, str]:
        found: Dict[str, str] = {}
        candidates = {"go.mod"}
        if not any(p.endswith(".go") for p in self.paths):
            return found
        for d in list(self.by_dir):
            while d and d + "/go.mod" not in candidates:
                candidates.add(d + "/go.mod")
                d = posixpath.dirname(d)
        for mod in sorted(candidates, key=len):
            text = read(mod)
            if not text:
                continue
            m = re.search(r"^module\s+(\S+)", text, re.M)
            if m:
                found[m.group(1).strip('"')] = posixpath.dirname(mod)
        return found

    def _ts_paths(self, read) -> List[tuple]:
        rules: List[tuple] = []
        for name in ("tsconfig.json", "jsconfig.json", "tsconfig.base.json", "tsconfig.app.json"):
            text = read(name)
            if not text:
                continue
            try:
                opts = json.loads(_strip_json_comments(text)).get("compilerOptions") or {}
            except (ValueError, AttributeError):
                continue
            base = posixpath.normpath(opts.get("baseUrl") or ".")
            base = "" if base == "." else base
            for alias, targets in (opts.get("paths") or {}).items():
                for target in targets or []:
                    rules.append((alias, posixpath.normpath(posixpath.join(base, target)) if base else target, base))
            if opts.get("baseUrl"):
                rules.append(("*", posixpath.join(base, "*") if base else "*", base))
        rules += [("@/*", "src/*", ""), ("~/*", "src/*", "")]
        return rules

    def _py_roots(self) -> List[str]:
        inits = {posixpath.dirname(p) for p in self.paths if posixpath.basename(p) == "__init__.py"}
        roots = {"", "src", "lib", "python"}
        for d in inits:
            parent = posixpath.dirname(d)
            if parent not in inits:
                roots.add(parent)
        return sorted(roots, key=lambda r: (len(r), r))

    def resolve(self, src: str, lang: str, imp: Import) -> List[str]:
        fn = getattr(self, "_" + {"typescript": "js", "javascript": "js", "kotlin": "jvm", "java": "jvm",
                                   "cpp": "c"}.get(lang, lang), None)
        if fn is None:
            return []
        try:
            found = fn(src, imp)
        except (ValueError, IndexError):
            return []
        return [p for p in dict.fromkeys(found) if p != src]

    def _first(self, candidates: Iterable[str]) -> List[str]:
        for c in candidates:
            c = posixpath.normpath(c)
            if c in self.paths:
                return [c]
        return []

    def _nearest(self, src: str, options: List[str]) -> List[str]:
        if not options:
            return []
        here = posixpath.dirname(src).split("/")

        def shared(p: str) -> int:
            n = 0
            for a, b in zip(here, p.split("/")):
                if a != b:
                    break
                n += 1
            return n
        return [max(options, key=lambda p: (shared(p), -len(p)))]

    def _by_suffix(self, src: str, key: str) -> List[str]:
        return self._nearest(src, self.suffix.get(key.lower().strip("/"), []))

    def _python(self, src: str, imp: Import) -> List[str]:
        spec = imp.spec
        level = len(spec) - len(spec.lstrip("."))
        module = spec[level:].replace(".", "/")
        bases: List[str]
        if level:
            base = posixpath.dirname(src)
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            bases = [base]
        else:
            bases = list(self.py_roots) + [posixpath.dirname(src)]
        out: List[str] = []
        for base in bases:
            root = posixpath.join(base, module) if module else base
            root = root.strip("/") if root not in ("", ".") else ""
            subs = []
            for name in imp.names:
                sub = self._first([f"{root}/{name}.py" if root else f"{name}.py",
                                   f"{root}/{name}/__init__.py" if root else f"{name}/__init__.py"])
                subs.extend(sub)
            whole = self._first([f"{root}.py", f"{root}/__init__.py", f"{root}.pyi"]) if root else self._first(["__init__.py"])
            if subs and len(subs) == len(imp.names):
                out.extend(subs)
            elif whole or subs:
                out.extend(whole + subs)
            if out:
                return out
        return out

    def _js_file(self, base: str) -> List[str]:
        base = posixpath.normpath(base)
        options = [base] + [base + e for e in JS_EXT] + [f"{base}/index{e}" for e in JS_EXT]
        if re.search(r"\.(m|c)?js$", base):
            stem = re.sub(r"\.(m|c)?js$", "", base)
            options += [stem + e for e in (".ts", ".tsx", ".mts", ".cts")]
        return self._first(options)

    def _js(self, src: str, imp: Import) -> List[str]:
        spec = imp.spec.split("?")[0]
        if spec.startswith("."):
            return self._js_file(posixpath.join(posixpath.dirname(src), spec))
        if spec.startswith("/"):
            return self._js_file(spec.lstrip("/"))
        for alias, target, _ in self.ts_paths:
            if alias.endswith("*"):
                head = alias[:-1]
                if spec.startswith(head) and (head or "/" in spec or alias == "*"):
                    found = self._js_file(target.replace("*", spec[len(head):], 1))
                    if found:
                        return found
            elif spec == alias:
                found = self._js_file(target)
                if found:
                    return found
        return []

    def _go(self, src: str, imp: Import) -> List[str]:
        for module, root in sorted(self.go_modules.items(), key=lambda kv: -len(kv[0])):
            if imp.spec == module or imp.spec.startswith(module + "/"):
                rel = imp.spec[len(module):].strip("/")
                d = posixpath.join(root, rel).strip("/") if root or rel else ""
                return [p for p in self.by_dir.get(d, []) if p.endswith(".go") and not p.endswith("_test.go")]
        return []

    def _jvm(self, src: str, imp: Import) -> List[str]:
        spec = imp.spec
        if spec.endswith(".*"):
            return self.packages.get(spec[:-2], [])[:25]
        found = self._by_suffix(src, spec.replace(".", "/"))
        if found:
            return found
        head = spec.rsplit(".", 1)[0]
        if head in self.packages:
            return self._by_suffix(src, head.replace(".", "/") + "/" + spec.rsplit(".", 1)[-1]) or []
        return []

    def _csharp(self, src: str, imp: Import) -> List[str]:
        return [p for p in self.packages.get(imp.spec, []) if p != src][:25]

    def _rust_mod_dir(self, src: str) -> str:
        d, name = posixpath.split(src)
        return d if name in ("lib.rs", "main.rs", "mod.rs") else posixpath.join(d, name[:-3])

    def _rust(self, src: str, imp: Import) -> List[str]:
        if imp.spec.startswith("mod "):
            base = posixpath.join(self._rust_mod_dir(src), imp.spec[4:])
            return self._first([base + ".rs", base + "/mod.rs"])
        parts = imp.spec.split("::")
        if parts[0] == "crate":
            roots = [r for r in self.rust_roots if src.startswith(r + "/") or not r] or self.rust_roots
            base = max(roots, key=len) if roots else posixpath.dirname(src)
            parts = parts[1:]
        elif parts[0] == "self":
            base, parts = self._rust_mod_dir(src), parts[1:]
        elif parts[0] == "super":
            base = posixpath.dirname(self._rust_mod_dir(src))
            parts = parts[1:]
            while parts and parts[0] == "super":
                base, parts = posixpath.dirname(base), parts[1:]
        else:
            return []
        for n in range(len(parts), 0, -1):
            path = posixpath.join(base, *parts[:n]) if base else "/".join(parts[:n])
            found = self._first([path + ".rs", path + "/mod.rs"])
            if found:
                return found
        return []

    def _c(self, src: str, imp: Import) -> List[str]:
        found = self._first([posixpath.join(posixpath.dirname(src), imp.spec), imp.spec, "include/" + imp.spec,
                             "src/" + imp.spec])
        if found:
            return found
        options = [p for p in self.suffix.get(STRIP_EXT.sub("", imp.spec).lower(), []) if p.lower().endswith(imp.spec.lower())]
        return self._nearest(src, options)

    def _ruby(self, src: str, imp: Import) -> List[str]:
        spec = imp.spec if imp.spec.endswith(".rb") else imp.spec + ".rb"
        if imp.local:
            return self._first([posixpath.join(posixpath.dirname(src), spec)])
        found = self._first(["lib/" + spec, spec, "app/" + spec])
        if found:
            return found
        options = [p for p in self.suffix.get(spec[:-3].lower(), [])]
        return options if len(options) == 1 else []

    def _php(self, src: str, imp: Import) -> List[str]:
        spec = imp.spec
        if spec.endswith(".php"):
            return self._first([posixpath.join(posixpath.dirname(src), spec.lstrip("/")), spec.lstrip("/")])
        parts = spec.replace("\\", "/").strip("/").split("/")
        for i in range(len(parts) - 1):
            found = self.suffix.get("/".join(parts[i:]).lower(), [])
            found = [p for p in found if p.endswith(".php")]
            if found:
                return self._nearest(src, found)
        return []
