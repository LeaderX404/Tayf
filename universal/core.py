"""Generic single-threaded event kernel for trusted, pure reference models."""
from dataclasses import dataclass, field
import hashlib
import heapq
import json
from typing import Callable

Value = tuple[int, ...]
Emission = tuple[str, int, Value]
MAX_QUEUE = 1024
MAX_TICK = 2**63 - 1
MAX_VALUE = 2**63 - 1
MAX_NODES = 64


def check_value(value, size):
    if type(value) is not tuple or len(value) != size or any(
        type(v) is not int or not -MAX_VALUE - 1 <= v <= MAX_VALUE for v in value
    ):
        raise ValueError("invalid signed 64-bit value vector")


@dataclass(frozen=True)
class Model:
    name: str  # Versioned identity, not a cryptographic measurement of the code.
    state_size: int
    inputs: tuple[tuple[str, int], ...]
    outputs: tuple[tuple[str, int], ...]
    transition: Callable[[Value, str, Value], tuple[Value, tuple[Emission, ...]]]


@dataclass(frozen=True)
class Node:
    name: str
    model: Model
    state: Value


@dataclass(frozen=True, order=True)
class Event:
    tick: int
    order: int
    target: str = field(compare=False)
    port: str = field(compare=False)
    value: Value = field(compare=False)


def ports(model, direction):
    items = getattr(model, direction)
    if type(items) is not tuple:
        raise ValueError("port declaration must be immutable")
    result = dict(items)
    if len(result) != len(items) or any(
        type(k) is not str or not k or type(n) is not int or not 0 <= n <= 64
        for k, n in items
    ):
        raise ValueError("bad port declaration")
    return result


class World:
    def __init__(self, nodes: tuple[Node, ...], links: tuple[tuple[str, str, str, str], ...]):
        self._nodes = {node.name: node for node in nodes}
        if not 0 < len(nodes) <= MAX_NODES or len(self._nodes) != len(nodes):
            raise ValueError("invalid or duplicate nodes")
        models = {}
        for node in nodes:
            if (type(node.name) is not str or not node.name or
                    type(node.model.name) is not str or not node.model.name or
                    type(node.model.state_size) is not int or
                    not 0 <= node.model.state_size <= 64):
                raise ValueError("invalid node/model")
            if node.model.name in models and models[node.model.name] != node.model:
                raise ValueError("conflicting model identity")
            models[node.model.name] = node.model
            check_value(node.state, node.model.state_size)
            ports(node.model, "inputs")
            ports(node.model, "outputs")
        if len(links) > MAX_QUEUE or len(set(links)) != len(links):
            raise ValueError("duplicate/excess links")
        self._links = tuple(sorted(links))
        for src, out, dst, inp in self._links:
            if src not in self._nodes or dst not in self._nodes:
                raise ValueError("unknown endpoint")
            a = ports(self._nodes[src].model, "outputs").get(out)
            b = ports(self._nodes[dst].model, "inputs").get(inp)
            if a is None or a != b:
                raise ValueError("incompatible link")
        self._queue: list[Event] = []
        self._next = self.tick = self.processed = 0

    def state(self, node):
        return self._nodes[node].state

    def _validate_event(self, tick, target, port, value):
        if type(tick) is not int or not self.tick <= tick <= MAX_TICK:
            raise ValueError("invalid event time")
        if target not in self._nodes:
            raise ValueError("unknown target")
        size = ports(self._nodes[target].model, "inputs").get(port)
        if size is None:
            raise ValueError("unknown input port")
        check_value(value, size)

    def schedule(self, tick, target, port, value):
        self._validate_event(tick, target, port, value)
        if len(self._queue) >= MAX_QUEUE or self._next >= MAX_TICK:
            raise ValueError("queue/sequence capacity")
        heapq.heappush(self._queue, Event(tick, self._next, target, port, value))
        self._next += 1

    def step(self):
        if not self._queue:
            return False
        e = self._queue[0]
        node = self._nodes[e.target]
        # Model functions are trusted pure transitions; reject before committing.
        state, emissions = node.model.transition(node.state, e.port, e.value)
        check_value(state, node.model.state_size)
        if type(emissions) is not tuple or len(emissions) > MAX_QUEUE:
            raise ValueError("invalid emission vector")
        planned = []
        for out, delay, value in emissions:
            size = ports(node.model, "outputs").get(out)
            if size is None or type(delay) is not int or not 1 <= delay <= MAX_TICK - e.tick:
                raise ValueError("invalid output/delay")
            check_value(value, size)
            routes = [(dst, inp) for src, op, dst, inp in self._links
                      if src == e.target and op == out]
            if not routes:
                raise ValueError("unwired output")
            for dst, inp in routes:
                self._validate_event(e.tick + delay, dst, inp, value)
                if len(self._queue) - 1 + len(planned) >= MAX_QUEUE or self._next + len(planned) >= MAX_TICK:
                    raise ValueError("queue/sequence capacity")
                planned.append((e.tick + delay, dst, inp, value))
        heapq.heappop(self._queue)
        self._nodes[e.target] = Node(node.name, node.model, state)
        self.tick = e.tick
        self.processed += 1
        for tick, dst, inp, value in planned:
            self.schedule(tick, dst, inp, value)
        return True

    def run(self, budget=1024):
        """Advance at most budget events; budget failure preserves committed steps."""
        if type(budget) is not int or not 0 <= budget <= MAX_QUEUE:
            raise ValueError("invalid run budget")
        for _ in range(budget):
            if not self.step():
                return
        if self._queue:
            raise RuntimeError("event budget exhausted")

    def snapshot(self):
        """Canonical checkpoint bytes, not a durable snapshot format or proof."""
        obj = {"schema": "tayf.u0.snapshot.v1", "tick": self.tick,
               "next": self._next, "processed": self.processed, "links": self._links,
               "nodes": [[n.name, n.model.name, n.model.inputs, n.model.outputs, n.state] for n in
                         sorted(self._nodes.values(), key=lambda n: n.name)],
               "queue": [[e.tick, e.order, e.target, e.port, e.value]
                         for e in sorted(self._queue)]}
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")

    def digest(self):
        return hashlib.sha256(self.snapshot()).hexdigest()

    def fork(self):
        """Clone state, queue and clock. Model code is shared and must stay pure."""
        other = World(tuple(self._nodes.values()), self._links)
        other._queue = self._queue.copy()
        other.tick, other._next, other.processed = self.tick, self._next, self.processed
        return other
