"""Blanks comments (and, for the code view, string contents) while keeping every offset and line, so regexes and brace matching see only real code."""

import re
from functools import lru_cache
from typing import List, Tuple

DQ = r'"(?:\\.|[^"\\\n])*"'
SQ = r"'(?:\\.|[^'\\\n])*'"
SQ_CHAR = r"'(?:\\.[^'\n]{0,9}|[^'\\\n])'"
BACKTICK = r"`(?:\\.|[^`\\])*`"
SLASH = r"//[^\n]*"
HASH = r"#[^\n]*"
BLOCK = r"/\*.*?\*/"

STYLES = {
    "c": (BLOCK, SLASH, DQ, SQ_CHAR),
    "js": (BLOCK, SLASH, r'"""(?:.|\n)*?"""', DQ, SQ, BACKTICK),
    "go": (BLOCK, SLASH, DQ, SQ_CHAR, BACKTICK),
    "rust": (BLOCK, SLASH, r'b?r(#*)"(?:.|\n)*?"\1', r'b?"(?:\\.|[^"\\])*"', SQ_CHAR),
    "jvm": (BLOCK, SLASH, r'"""(?:.|\n)*?"""', r'@"(?:[^"]|"")*"', r'\$"(?:\\.|[^"\\\n])*"', DQ, SQ_CHAR),
    "ruby": (r"^=begin\b(?:.|\n)*?^=end\b", HASH, DQ, SQ),
    "php": (BLOCK, SLASH, r"#(?!\[)[^\n]*", DQ, SQ),
    "python": (r'"""(?:.|\n)*?"""', r"'''(?:.|\n)*?'''", HASH, DQ, SQ),
}

FAMILY = {
    "javascript": "js", "typescript": "js", "go": "go", "rust": "rust", "c": "c", "cpp": "c",
    "java": "jvm", "kotlin": "jvm", "csharp": "jvm", "ruby": "ruby", "php": "php", "python": "python",
}


@lru_cache(maxsize=None)
def _pattern(family: str) -> "re.Pattern[str]":
    return re.compile("|".join(f"(?:{p})" for p in STYLES[family]), re.S | re.M)


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def is_comment(token: str) -> bool:
    return token.startswith(("//", "/*", "#", "=begin")) and not token.startswith("#[")


def _template(text: str, i: int) -> Tuple[int, List[Tuple[int, int]]]:
    n = len(text)
    j = i + 1
    keep: List[Tuple[int, int]] = []
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "`":
            return j + 1, keep
        if c == "$" and text.startswith("{", j + 1):
            k, depth = j + 2, 1
            while k < n and depth:
                ch = text[k]
                if ch == "`":
                    k = _template(text, k)[0]
                    continue
                if ch in "\"'":
                    k += 1
                    while k < n and text[k] not in (ch, "\n"):
                        k += 2 if text[k] == "\\" else 1
                    k += 1
                    continue
                depth += {"{": 1, "}": -1}.get(ch, 0)
                k += 1
            keep.append((j + 2, k - 1))
            j = k
            continue
        j += 1
    return n, keep


def mask(text: str, lang: str) -> Tuple[str, str]:
    family = FAMILY.get(lang, "c")
    pattern = _pattern(family)
    code, plain = [], []
    last = 0
    pos = 0
    while True:
        m = pattern.search(text, pos)
        if not m:
            break
        start, end = m.span()
        if family == "js" and text[start] == "`":
            end, keep = _template(text, start)
            code.append(text[last:start])
            plain.append(text[last:end])
            inner = list(_blank(text[start + 1:end - 1]))
            for a, b in keep:
                inner[a - start - 1:b - start - 1] = text[a:b]
            code.append("`" + "".join(inner) + ("`" if end - start >= 2 else ""))
            last = pos = end
            continue
        pos = end if end > start else start + 1
        code.append(text[last:start])
        plain.append(text[last:start])
        token = m.group(0)
        blank = _blank(token)
        if is_comment(token):
            code.append(blank)
            plain.append(blank)
        else:
            quote = len(token) - len(token.lstrip("@$br#"))
            inner = token[quote + 1:-1] if len(token) >= quote + 2 else ""
            code.append(token[:quote + 1] + _blank(inner) + token[len(token) - 1:] if inner else token)
            plain.append(token)
        last = end
    code.append(text[last:])
    plain.append(text[last:])
    return "".join(code), "".join(plain)
