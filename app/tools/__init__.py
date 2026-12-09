"""The module's tools, made from the service they share."""

from typing import List

from kit import Tool

from ..service import Service
from .indexing import GetRepoMap, IndexRepo
from .structure import FindDeadCode, FindHotspots, GetStats, ShowDependencies
from .symbols import FindReferences, FindSymbol, ShowOutline


def make_tools(service: Service) -> List[Tool]:
    return [IndexRepo(service), GetRepoMap(service), FindSymbol(service), ShowOutline(service), FindReferences(service),
            ShowDependencies(service), FindHotspots(service), FindDeadCode(service), GetStats(service)]
