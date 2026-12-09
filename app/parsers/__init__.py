"""Parses one source file by its language into symbols, imports and the names it uses."""

from ..model import Parsed
from .curly import parse_c, parse_go, parse_js, parse_jvm, parse_php, parse_rust
from .indented import parse_python, parse_ruby

PARSERS = {
    "python": parse_python, "javascript": parse_js, "typescript": parse_js, "go": parse_go,
    "java": parse_jvm, "kotlin": parse_jvm, "csharp": parse_jvm, "rust": parse_rust,
    "c": parse_c, "cpp": parse_c, "ruby": parse_ruby, "php": parse_php,
}


def parse(text: str, lang: str) -> Parsed:
    fn = PARSERS.get(lang)
    if fn is None:
        return Parsed()
    return fn(text, lang)
