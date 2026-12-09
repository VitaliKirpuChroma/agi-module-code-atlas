"""What a parser gives back for one file: its symbols, its imports, the names it uses and a complexity count."""

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class Symbol:
    name: str
    kind: str
    line: int
    end_line: int = 0
    signature: str = ""
    parent: str = ""
    doc: str = ""
    exported: bool = True
    flags: str = ""


@dataclass
class Import:
    spec: str
    line: int
    names: List[str] = field(default_factory=list)
    local: bool = True


@dataclass
class Parsed:
    symbols: List[Symbol] = field(default_factory=list)
    imports: List[Import] = field(default_factory=list)
    refs: Dict[str, List[int]] = field(default_factory=dict)
    complexity: int = 0
    sloc: int = 0
    package: str = ""

    def use(self, name: str, line: int) -> None:
        self.refs.setdefault(name, []).append(line)
