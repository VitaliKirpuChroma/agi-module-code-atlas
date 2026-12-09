"""Regex parsers for the brace languages: JavaScript/TypeScript, Go, Java/Kotlin/C#, Rust, C/C++ and PHP."""

import re
from typing import List

from ..model import Import, Parsed
from .engine import KEYWORDS, Source

M = re.M
CONTROL = {"if", "for", "while", "switch", "catch", "return", "new", "else", "do", "try", "foreach", "using",
           "lock", "fixed", "sizeof", "typeof", "when", "throw", "match", "loop", "unsafe", "synchronized", "await",
           "elseif", "with", "assert", "defined", "case", "in", "of", "delete", "void", "yield"}


def _fn_ok(name: str) -> bool:
    return bool(name) and name not in CONTROL


JS_CLASS = re.compile(r"^[ \t]*(export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)", M)
JS_IFACE = re.compile(r"^[ \t]*(export\s+)?(?:declare\s+)?(interface|enum|namespace|module)\s+([A-Za-z_$][\w$.]*)", M)
JS_CONST_ENUM = re.compile(r"^[ \t]*(export\s+)?(?:declare\s+)?const\s+enum\s+([A-Za-z_$][\w$]*)", M)
JS_TYPE = re.compile(r"^[ \t]*(export\s+)?(?:declare\s+)?type\s+([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*=", M)
JS_FUNC = re.compile(r"^[ \t]*(export\s+)?(?:default\s+)?(?:declare\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)", M)
JS_ARROW = re.compile(r"^[ \t]*(export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=\s*(?:async\s+)?"
                      r"(?:function\b|(?:\([^()]*(?:\([^()]*\)[^()]*)*\)|[A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=>\s*(\{)?)", M)
JS_CONST = re.compile(r"^(export\s+)(?:const|let|var)\s+([A-Za-z_$][\w$]*)", M)
JS_METHOD = re.compile(r"^[ \t]*((?:(?:static|async|public|private|protected|readonly|override|abstract|get|set|declare)\s+)*)"
                       r"(#?[A-Za-z_$][\w$]*)\s*(?:<[^>()]*>)?\s*\(", M)
JS_FIELD_FN = re.compile(r"^[ \t]*((?:(?:static|public|private|protected|readonly)\s+)*)(#?[A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=\s*"
                         r"(?:async\s+)?(?:\([^()]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=>", M)
JS_WRAPPER = re.compile(r"^[ \t]*(?:[;!]?\([ \t]*|!)(?:async\s+)?(?:function\s*\w*\s*\([^)]*\)|\([^)]*\)\s*=>)\s*\{|"
                        r"^[ \t]*define\s*\((?:[^{]*?)function\s*\([^)]*\)\s*\{", M)
JS_IMPORTS = [
    re.compile(r"\bfrom\s*['\"]([^'\"\n]+)['\"]"),
    re.compile(r"^[ \t]*import\s*['\"]([^'\"\n]+)['\"]", M),
    re.compile(r"\brequire\s*\(\s*['\"]([^'\"\n]+)['\"]\s*\)"),
    re.compile(r"\bimport\s*\(\s*['\"]([^'\"\n]+)['\"]\s*\)"),
]


def parse_js(text: str, lang: str) -> Parsed:
    src, out = Source(text, lang), Parsed()
    code = src.code
    for m in JS_WRAPPER.finditer(code):
        if src.depth(m.start()) == 0:
            src.container("", "wrapper", m.end() - 1)
    for m in sorted(list(JS_CLASS.finditer(code)) + list(JS_IFACE.finditer(code)), key=lambda m: m.start()):
        if not src.at_container_level(m.start()):
            continue
        if m.re is JS_CLASS:
            name, kind, exported = m.group(2), "class", bool(m.group(1))
        else:
            name, kind, exported = m.group(3), m.group(2), bool(m.group(1))
            if kind == "module" and not re.match(r"[A-Za-z_$]", name):
                continue
        src.symbol(out, kind, name, m.start(), parent=src.parent(m.start()), exported=exported)
        src.container(name, kind, m.start())
    classes = ("class",)
    for m in JS_CONST_ENUM.finditer(code):
        if src.at_container_level(m.start()):
            src.symbol(out, "enum", m.group(2), m.start(), exported=bool(m.group(1)))
    for m in JS_TYPE.finditer(code):
        if src.at_container_level(m.start()):
            src.symbol(out, "type", m.group(2), m.start(), block=False, exported=bool(m.group(1)))
    for m in JS_FUNC.finditer(code):
        if src.at_container_level(m.start()) and not src.parent(m.start(), classes):
            src.symbol(out, "function", m.group(2), m.start(), parent=src.parent(m.start()), exported=bool(m.group(1)))
    seen = set()
    for m in JS_ARROW.finditer(code):
        if src.at_container_level(m.start()) and not src.parent(m.start(), classes):
            seen.add(m.start())
            braced = m.group(3) is not None or m.group(0).rstrip().endswith("function")
            src.symbol(out, "function", m.group(2), m.start(), block=braced, exported=bool(m.group(1)))
    for m in JS_CONST.finditer(code):
        if m.start() not in seen and src.depth(m.start()) == 0:
            src.symbol(out, "const", m.group(2), m.start(), block=False, exported=True)
    for c in [c for c in src.containers if c[3] in ("class", "interface")]:
        for m in list(JS_METHOD.finditer(code, c[0], c[1])) + list(JS_FIELD_FN.finditer(code, c[0], c[1])):
            name = m.group(2)
            if not _fn_ok(name) or src.depth(m.start()) != len(src.enclosing(m.start())):
                continue
            if src.parent(m.start()) != c[2]:
                continue
            private = name.startswith("#") or "private" in (m.group(1) or "")
            block = c[3] == "class"
            src.symbol(out, "method", name.lstrip("#"), m.start(), block=block, parent=c[2], exported=not private)
    for pattern in JS_IMPORTS:
        for m in pattern.finditer(src.plain):
            spec = m.group(1)
            out.imports.append(Import(spec, src.line(m.start()), local=spec.startswith((".", "/", "@/", "~/", "#"))))
    out.symbols.sort(key=lambda s: s.line)
    return src.finish(out)


GO_PKG = re.compile(r"^package\s+(\w+)", M)
GO_IMPORT_ONE = re.compile(r"^import\s+(?:[\w.]+\s+)?\"([^\"]+)\"", M)
GO_IMPORT_BLOCK = re.compile(r"^import\s*\((.*?)^\)", M | re.S)
GO_FUNC = re.compile(r"^func\s+(?:\(\s*(?:\w+\s+)?\*?\s*([A-Za-z_]\w*)[^)]*\)\s*)?([A-Za-z_]\w*)", M)
GO_TYPE = re.compile(r"^type\s+([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)?(struct|interface|func|=)?", M)
GO_TYPE_BLOCK = re.compile(r"^type\s*\((.*?)^\)", M | re.S)
GO_VAR = re.compile(r"^(?:var|const)\s+([A-Za-z_]\w*)", M)


def parse_go(text: str, lang: str = "go") -> Parsed:
    src, out = Source(text, lang), Parsed()
    code = src.code
    m = GO_PKG.search(code)
    out.package = m.group(1) if m else ""
    for m in GO_TYPE.finditer(code):
        kind = {"struct": "struct", "interface": "interface"}.get(m.group(2) or "", "type")
        src.symbol(out, kind, m.group(1), m.start(), block=kind != "type", exported=m.group(1)[0].isupper())
    for block in GO_TYPE_BLOCK.finditer(code):
        for m in re.finditer(r"^\s+([A-Za-z_]\w*)\s+(struct|interface)?", block.group(1), M):
            at = block.start(1) + m.start(1)
            if src.depth(at) == 0:
                kind = {"struct": "struct", "interface": "interface"}.get(m.group(2) or "", "type")
                src.symbol(out, kind, m.group(1), at, block=kind != "type", exported=m.group(1)[0].isupper())
    for m in GO_FUNC.finditer(code):
        name, recv = m.group(2), m.group(1) or ""
        src.symbol(out, "method" if recv else "function", name, m.start(), parent=recv, exported=name[0].isupper())
    for m in GO_VAR.finditer(code):
        src.symbol(out, "var", m.group(1), m.start(), block=False, exported=m.group(1)[0].isupper())
    for m in GO_IMPORT_ONE.finditer(src.plain):
        out.imports.append(Import(m.group(1), src.line(m.start())))
    for block in GO_IMPORT_BLOCK.finditer(src.plain):
        for m in re.finditer(r"\"([^\"]+)\"", block.group(1)):
            out.imports.append(Import(m.group(1), src.line(block.start(1) + m.start())))
    for imp in out.imports:
        imp.local = "." in imp.spec.split("/")[0]
    out.symbols.sort(key=lambda s: s.line)
    return src.finish(out)


JVM_MODS = (r"(?:(?:public|private|protected|internal|abstract|final|static|sealed|open|data|partial|inner|enum|annotation|"
            r"value|readonly|unsafe|new|override|virtual|async|extern|synchronized|native|default|strictfp|transient|"
            r"suspend|inline|operator|infix|tailrec|external|const|lateinit|actual|expect|companion|file|required|ref)\s+)*")
MOD_WORDS = set(re.findall(r"[a-z]+", JVM_MODS))
JVM_CLASS = re.compile(r"^[ \t]*(?:@\w+(?:\([^)]*\))?\s+)*(" + JVM_MODS + r")(class|interface|enum|record|struct|object|"
                       r"@interface)\s+([A-Za-z_]\w*)", M)
JVM_COMPANION = re.compile(r"^[ \t]*companion\s+object\b", M)
JAVA_METHOD = re.compile(r"^[ \t]*(?:@\w+(?:\([^)]*\))?\s+)*(" + JVM_MODS + r")(?:<[^>]+>\s+)?([\w<>\[\],.?]+(?:\s*<[^>]*>)?(?:\[\])*)\s+"
                         r"([A-Za-z_]\w*)\s*(?:<[^>]+>)?\s*\(", M)
JAVA_CTOR = re.compile(r"^[ \t]*(?:@\w+(?:\([^)]*\))?\s+)*((?:(?:public|private|protected|internal|static)\s+)+)([A-Z]\w*)\s*\(", M)
KOTLIN_FUN = re.compile(r"^[ \t]*(?:@\w+(?:\([^)]*\))?\s+)*(" + JVM_MODS + r")fun\s+(?:<[^>]+>\s*)?(?:([\w.<>?]+)\.)?"
                        r"([A-Za-z_]\w*)\s*\(", M)
JVM_PACKAGE = re.compile(r"^\s*(?:package|namespace)\s+([\w.]+)\s*(;|\{|$)", M)
JVM_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+(?:\.\*)?)(?:\s+as\s+\w+)?\s*;?", M)
CS_USING = re.compile(r"^\s*(?:global\s+)?using\s+(?:static\s+)?([\w.]+)\s*;", M)


def _jvm_exported(lang: str, mods: str, in_interface: bool) -> bool:
    if lang == "kotlin":
        return not re.search(r"\b(private|internal)\b", mods)
    return in_interface or bool(re.search(r"\b(public|protected)\b", mods))


def parse_jvm(text: str, lang: str) -> Parsed:
    src, out = Source(text, lang), Parsed()
    code = src.code
    for m in JVM_PACKAGE.finditer(code):
        out.package = m.group(1)
        if lang == "csharp" and m.group(2) == "{":
            src.container(m.group(1), "namespace", m.start())
        break
    for m in JVM_CLASS.finditer(code):
        if not src.at_container_level(m.start()):
            continue
        kind = {"@interface": "interface", "object": "object"}.get(m.group(2), m.group(2))
        src.symbol(out, kind, m.group(3), m.start(), parent=src.parent(m.start(), ("class", "interface", "enum", "record",
                                                                                     "struct", "object")),
                   exported=_jvm_exported(lang, m.group(1), False))
        src.container(m.group(3), kind, m.start())
    for m in JVM_COMPANION.finditer(code):
        if src.at_container_level(m.start()):
            src.container(src.parent(m.start()), "object", m.start())
    types = ("class", "interface", "enum", "record", "struct", "object")
    pattern = KOTLIN_FUN if lang == "kotlin" else JAVA_METHOD
    for m in pattern.finditer(code):
        name = m.group(3)
        if not _fn_ok(name) or not src.at_container_level(m.start()):
            continue
        if lang != "kotlin" and m.group(2) in CONTROL | {"return", "else", "new", "throw", "await", "yield", "goto"}:
            continue
        parent = src.parent(m.start(), types) or (m.group(2) if lang == "kotlin" else "")
        if lang != "kotlin" and (not parent or name == parent or m.group(2) in MOD_WORDS):
            continue
        in_iface = any(c[3] == "interface" and c[2] == parent for c in src.containers)
        src.symbol(out, "method" if parent else "function", name, m.start(), parent=parent,
                   exported=_jvm_exported(lang, m.group(1), in_iface))
    if lang != "kotlin":
        for m in JAVA_CTOR.finditer(code):
            parent = src.parent(m.start(), types)
            if parent == m.group(2) and src.at_container_level(m.start()):
                src.symbol(out, "constructor", m.group(2), m.start(), parent=parent,
                           exported=_jvm_exported(lang, m.group(1), False))
    if lang == "csharp":
        for m in CS_USING.finditer(src.plain):
            out.imports.append(Import(m.group(1), src.line(m.start())))
    else:
        for m in JVM_IMPORT.finditer(src.plain):
            out.imports.append(Import(m.group(1), src.line(m.start())))
    root = out.package.split(".")[0] if out.package else ""
    for imp in out.imports:
        imp.local = bool(root) and imp.spec.split(".")[0] == root
    out.symbols.sort(key=lambda s: s.line)
    return src.finish(out)


RS_ITEM = re.compile(r"^[ \t]*(pub(?:\([^)]*\))?\s+)?(?:(?:async|const|unsafe|default)\s+)*(?:extern\s+\"[^\"]*\"\s+)?"
                     r"(fn|struct|enum|trait|type|union|mod|macro_rules!)\s*([A-Za-z_]\w*)", M)
RS_IMPL = re.compile(r"^[ \t]*(?:unsafe\s+)?impl\s*(?:<[^{]*?>)?\s*(?:([\w:<>, &']+?)\s+for\s+)?([\w:]+)", M)
RS_USE = re.compile(r"^[ \t]*(?:pub(?:\([^)]*\))?\s+)?use\s+([^;]+);", M)


def _rust_uses(spec: str) -> List[str]:
    spec = re.sub(r"\s+", "", re.sub(r"\s+as\s+\w+", "", spec))
    m = re.match(r"(.*?)::\{(.*)\}$", spec)
    if not m:
        return [spec]
    head, items, depth, cur = m.group(1), [], 0, ""
    for ch in m.group(2):
        if ch == "," and depth == 0:
            items.append(cur)
            cur = ""
            continue
        depth += {"{": 1, "}": -1}.get(ch, 0)
        cur += ch
    items.append(cur)
    out: List[str] = []
    for item in filter(None, items):
        out.extend([head] if item == "self" else _rust_uses(head + "::" + item))
    return out


def parse_rust(text: str, lang: str = "rust") -> Parsed:
    src, out = Source(text, lang), Parsed()
    code = src.code
    items = sorted(list(RS_ITEM.finditer(code)) + list(RS_IMPL.finditer(code)), key=lambda m: m.start())
    for m in items:
        if not src.at_container_level(m.start()):
            continue
        if m.re is RS_IMPL:
            target = m.group(2).split("::")[-1]
            sym = src.symbol(out, "impl", target, m.start(), parent="", exported=True)
            sym.flags = "trait:" + m.group(1).strip() if m.group(1) else ""
            src.container(target, "impl", m.start())
            continue
        pub, kind, name = bool(m.group(1)), m.group(2), m.group(3)
        if kind == "macro_rules!":
            kind = "macro"
        parent = src.parent(m.start(), ("impl", "trait"))
        if kind == "fn":
            kind = "method" if parent else "function"
        in_trait = any(c[3] == "trait" and c[2] == parent for c in src.containers)
        if kind == "mod" and src.body(m.start()) is None:
            out.imports.append(Import("mod " + name, src.line(m.start())))
        src.symbol(out, kind, name, m.start(), parent=parent, exported=pub or in_trait)
        if kind in ("trait", "mod"):
            src.container(name, kind, m.start())
    for m in RS_USE.finditer(src.plain):
        for spec in _rust_uses(m.group(1)):
            out.imports.append(Import(spec, src.line(m.start()),
                                      local=spec.startswith(("crate::", "self::", "super::"))))
    out.symbols.sort(key=lambda s: s.line)
    return src.finish(out)


C_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include[ \t]*([<\"])([^>\"\n]+)[>\"]", M)
C_TYPE = re.compile(r"^[ \t]*(?:template\s*<[^>]*>\s*)?(?:typedef\s+)?(class|struct|union|enum(?:\s+class)?)\s+"
                    r"(?:\w+\s+)?([A-Za-z_]\w*)\s*(?:final\s*)?(?::[^;{]*)?\{", M)
C_NAMESPACE = re.compile(r"^[ \t]*namespace\s+([\w:]+)\s*\{", M)
C_EXTERN = re.compile(r"^[ \t]*extern\s+\"C\"\s*\{", M)
C_FUNC = re.compile(r"^[ \t]*((?:[A-Za-z_][\w:<>,*& \t]*?[ \t*&\n]+))?([A-Za-z_~][\w~]*(?:::[A-Za-z_~][\w~]*)*|operator\s*\S+)"
                    r"\s*\(([^;{}()]*(?:\([^()]*\)[^;{}()]*)*)\)\s*(?:const\s*)?(?:noexcept\s*)?(?:override\s*)?"
                    r"(?:final\s*)?(?:->\s*[\w:<>*&\s]+)?(?::[^;{]*)?\{", M)
C_DECL = re.compile(r"^[ \t]*((?:virtual|static|inline|explicit|constexpr|friend|[\w:<>,*&]+)[ \t*&]+)*?([A-Za-z_~][\w~]*)"
                    r"[ \t]*\([^;{}()]*(?:\([^()]*\)[^;{}()]*)*\)[ \t]*(?:const[ \t]*)?(?:noexcept[ \t]*)?(?:override[ \t]*)?"
                    r"(?:=[ \t]*(?:0|default|delete)[ \t]*)?;", M)
C_DEFINE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+([A-Za-z_]\w*)", M)


def parse_c(text: str, lang: str) -> Parsed:
    src, out = Source(text, lang), Parsed()
    code = src.code
    marks = sorted(list(C_NAMESPACE.finditer(code)) + list(C_EXTERN.finditer(code)) + list(C_TYPE.finditer(code)),
                   key=lambda m: m.start())
    for m in marks:
        if not src.at_container_level(m.start()):
            continue
        if m.re is C_EXTERN:
            src.container("", "extern", m.start())
        elif m.re is C_NAMESPACE:
            src.container(m.group(1), "namespace", m.start())
        else:
            kind = "enum" if m.group(1).startswith("enum") else m.group(1)
            src.symbol(out, kind, m.group(2), m.start(), parent=src.parent(m.start(), ("class", "struct")))
            src.container(m.group(2), kind, m.start())
    for m in C_FUNC.finditer(code):
        name = m.group(2)
        last = name.split("::")[-1]
        if not _fn_ok(last) or not src.at_container_level(m.start()):
            continue
        prefix = (m.group(1) or "").strip()
        if prefix.split() and prefix.split()[-1] in ("return", "else", "new", "delete", "throw"):
            continue
        parent = name.split("::")[-2] if "::" in name else src.parent(m.start(), ("class", "struct"))
        kind = "method" if parent else "function"
        src.symbol(out, kind, last, m.start(), parent=parent, exported="static" not in prefix.split())
    for m in C_DECL.finditer(code):
        parent = src.parent(m.start(), ("class", "struct"))
        name = m.group(2)
        if parent and _fn_ok(name) and src.at_container_level(m.start()):
            src.symbol(out, "method", name, m.start(), block=False, parent=parent)
    for m in C_DEFINE.finditer(src.plain):
        src.symbol(out, "macro", m.group(1), m.start(), block=False, exported=True)
    for m in C_INCLUDE.finditer(src.plain):
        out.imports.append(Import(m.group(2), src.line(m.start()), local=m.group(1) == "\""))
    out.symbols.sort(key=lambda s: s.line)
    return src.finish(out)


PHP_NS = re.compile(r"^\s*namespace\s+([\w\\]+)\s*[;{]", M)
PHP_USE = re.compile(r"^\s*use\s+(?:function\s+|const\s+)?([\w\\]+)(?:\s+as\s+\w+)?\s*;", M)
PHP_REQ = re.compile(r"\b(?:require|include)(?:_once)?\s*\(?\s*(?:__DIR__\s*\.\s*)?['\"]([^'\"]+)['\"]")
PHP_CLASS = re.compile(r"^[ \t]*(?:(?:abstract|final|readonly)\s+)*(class|interface|trait|enum)\s+([A-Za-z_]\w*)", M)
PHP_FUNC = re.compile(r"^[ \t]*((?:(?:public|private|protected|static|abstract|final)\s+)*)function\s+&?\s*([A-Za-z_]\w*)\s*\(", M)


def parse_php(text: str, lang: str = "php") -> Parsed:
    src, out = Source(text, lang), Parsed()
    code = src.code
    m = PHP_NS.search(code)
    out.package = m.group(1) if m else ""
    for m in PHP_CLASS.finditer(code):
        src.symbol(out, m.group(1), m.group(2), m.start())
        src.container(m.group(2), m.group(1), m.start())
    for m in PHP_FUNC.finditer(code):
        parent = src.parent(m.start(), ("class", "interface", "trait", "enum"))
        if parent and src.depth(m.start()) != len(src.enclosing(m.start())):
            continue
        if not parent and src.depth(m.start()) > len(src.enclosing(m.start())):
            continue
        src.symbol(out, "method" if parent else "function", m.group(2), m.start(), parent=parent,
                   exported="private" not in m.group(1))
    for m in PHP_USE.finditer(src.plain):
        if not src.parent(m.start(), ("class", "interface", "trait", "enum")):
            out.imports.append(Import(m.group(1), src.line(m.start())))
    for m in PHP_REQ.finditer(src.plain):
        out.imports.append(Import(m.group(1), src.line(m.start())))
    out.symbols.sort(key=lambda s: s.line)
    return src.finish(out)
