"""Dependency graphs of the api's modules: a workspace's tiles, a pipeline's upstreams.

A graph maps each node to the nodes it depends on. The order is the standard library's
(graphlib.TopologicalSorter), with ties broken by the caller's key; whether a new dependency would
close a loop is a question of reachability, asked the same way by both modules (they used to keep
a cycle check each).
"""

from __future__ import annotations

import graphlib
import heapq
from collections.abc import Callable, Hashable, Iterable, Mapping
from typing import Any, TypeVar

Node = TypeVar("Node", bound=Hashable)


def ordered(deps: Mapping[Node, Iterable[Node]], key: Callable[[Node], Any]) -> list[Node]:
    """Every node after the nodes it depends on; among those ready at once, the smallest `key`
    first. Raises graphlib.CycleError when the dependencies form a loop."""
    sorter = graphlib.TopologicalSorter({node: set(on) for node, on in deps.items()})
    sorter.prepare()
    ready: list[tuple[Any, int, Node]] = []
    # The counter keeps heapq from comparing two nodes whose keys tie.
    seq = 0
    out: list[Node] = []

    def push(nodes: Iterable[Node]) -> None:
        nonlocal seq
        for node in nodes:
            heapq.heappush(ready, (key(node), seq, node))
            seq += 1

    push(sorter.get_ready())
    while ready:
        _, _, node = heapq.heappop(ready)
        out.append(node)
        sorter.done(node)
        push(sorter.get_ready())
    return out


def reaches(deps: Mapping[Node, Iterable[Node]], sources: Iterable[Node], target: Node) -> bool:
    """Whether `target` is one of `sources` or something they depend on, directly or not: giving
    `target` those sources as dependencies would close a loop."""
    stack = list(sources)
    seen: set[Node] = set()
    while stack:
        current = stack.pop()
        if current == target:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(deps.get(current, ()))
    return False


def dependents(deps: Mapping[Node, Iterable[Node]], root: Node) -> set[Node]:
    """Every node that depends on `root`, directly or through others; `root` itself is not one."""
    users: dict[Node, list[Node]] = {}
    for node, on in deps.items():
        for upstream in on:
            users.setdefault(upstream, []).append(node)
    found: set[Node] = set()
    stack = [root]
    while stack:
        for node in users.get(stack.pop(), ()):
            if node != root and node not in found:
                found.add(node)
                stack.append(node)
    return found
