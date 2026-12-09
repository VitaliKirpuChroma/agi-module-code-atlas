"""Graph algorithms over the file graph: weighted PageRank (optionally personalised), strongly connected components and the shortest cycle through them."""

from collections import defaultdict, deque
from typing import Dict, Hashable, Iterable, List, Optional, Sequence, Tuple

Edge = Tuple[Hashable, Hashable, float]


def pagerank(nodes: Sequence[Hashable], edges: Iterable[Edge], *, damping: float = 0.85, iterations: int = 60,
             tolerance: float = 1e-9, personal: Optional[Dict[Hashable, float]] = None) -> Dict[Hashable, float]:
    n = len(nodes)
    if n == 0:
        return {}
    index = {node: i for i, node in enumerate(nodes)}
    out_weight = [0.0] * n
    incoming: List[List[Tuple[int, float]]] = [[] for _ in range(n)]
    for src, dst, w in edges:
        if src == dst or w <= 0 or src not in index or dst not in index:
            continue
        s, d = index[src], index[dst]
        out_weight[s] += w
        incoming[d].append((s, w))
    if personal:
        total = sum(max(0.0, personal.get(node, 0.0)) for node in nodes)
        base = [max(0.0, personal.get(node, 0.0)) / total for node in nodes] if total > 0 else [1.0 / n] * n
    else:
        base = [1.0 / n] * n
    rank = list(base)
    dangling = [i for i in range(n) if out_weight[i] == 0]
    for _ in range(iterations):
        leak = damping * sum(rank[i] for i in dangling)
        new = [(1 - damping) * base[i] + leak * base[i] for i in range(n)]
        for d in range(n):
            acc = 0.0
            for s, w in incoming[d]:
                acc += rank[s] * w / out_weight[s]
            new[d] += damping * acc
        delta = sum(abs(a - b) for a, b in zip(new, rank))
        rank = new
        if delta < tolerance:
            break
    return {node: rank[i] for i, node in enumerate(nodes)}


def strongly_connected(nodes: Iterable[Hashable], edges: Iterable[Tuple[Hashable, Hashable]]) -> List[List[Hashable]]:
    graph: Dict[Hashable, List[Hashable]] = defaultdict(list)
    all_nodes = list(dict.fromkeys(nodes))
    for a, b in edges:
        if a != b:
            graph[a].append(b)
    index: Dict[Hashable, int] = {}
    low: Dict[Hashable, int] = {}
    on_stack = set()
    stack: List[Hashable] = []
    found: List[List[Hashable]] = []
    counter = 0
    for root in all_nodes:
        if root in index:
            continue
        work = [(root, iter(graph.get(root, ())))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(graph.get(nxt, ()))))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    top = stack.pop()
                    on_stack.discard(top)
                    comp.append(top)
                    if top == node:
                        break
                if len(comp) > 1:
                    found.append(comp)
    return found


def shortest_cycle(component: Sequence[Hashable], edges: Iterable[Tuple[Hashable, Hashable]]) -> List[Hashable]:
    members = set(component)
    graph: Dict[Hashable, List[Hashable]] = defaultdict(list)
    for a, b in edges:
        if a in members and b in members and a != b:
            graph[a].append(b)
    best: List[Hashable] = []
    for start in sorted(component, key=str)[:50]:
        prev: Dict[Hashable, Hashable] = {start: start}
        queue = deque([start])
        done = False
        while queue and not done:
            node = queue.popleft()
            for nxt in graph[node]:
                if nxt == start:
                    path = [node]
                    while path[-1] != start:
                        path.append(prev[path[-1]])
                    path.reverse()
                    if not best or len(path) < len(best):
                        best = path
                    done = True
                    break
                if nxt not in prev:
                    prev[nxt] = node
                    queue.append(nxt)
        if best and len(best) == 2:
            break
    return best
