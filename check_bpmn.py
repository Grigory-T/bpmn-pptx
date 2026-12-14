"""BPMN Control-Flow Model Checker for one saved PowerPoint slide."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
import posixpath
import sys
from urllib.parse import unquote
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
CONTROL = {"START", "END", "TASK", "XOR", "OR", "AND"}
LIMIT_STATES = 10000
LIMIT_STEPS = 50000
LIMIT_TOKENS = 64


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: str = ""
    execution: str = ""
    properties: str = ""
    incomplete: str = ""

    @property
    def status(self):
        if self.errors:
            return "FAIL"
        if self.incomplete:
            return "INCOMPLETE"
        return "WARN" if self.warnings else "PASS"

    def report(self, file, number):
        lines = [f"{self.status}   {file.name}   Slide {number}"]
        if self.summary:
            lines.append(self.summary)
        if self.execution:
            coverage = "PARTIAL" if self.incomplete else "COMPLETE"
            lines.append(f"Search   {coverage}   {self.execution}")
        else:
            lines.append("Search   SKIPPED")
        if self.properties:
            lines.append(self.properties)
        if self.incomplete:
            lines.append("INCOMPLETE   " + self.incomplete)
        for label, items in (("Errors", self.errors), ("Warnings", self.warnings)):
            if items:
                lines.extend(["", f"{label} ({len(items)})", *items[:10]])
                if len(items) > 10:
                    lines.append(f"... {len(items)-10} more. Fix these and rerun.")
        if self.execution:
            if self.errors or self.warnings:
                lines.append("")
            lines.append("Scope   One instance. Finish = zero live tokens. Conditions ignored.")
        return "\n".join(lines) + "\n"


@dataclass
class Graph:
    kinds: dict[str, str] = field(default_factory=dict)
    flows: dict[str, tuple[str, str]] = field(default_factory=dict)
    incoming: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    outgoing: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    # Keep native IDs out of graph keys and firing order. Synthetic graphs
    # in tests can use their original names without any PowerPoint metadata.
    node_refs: dict[str, str] = field(default_factory=dict)
    flow_refs: dict[str, str] = field(default_factory=dict)

    def node(self, key):
        return self.node_refs.get(key, key)

    def flow(self, key):
        return self.flow_refs.get(key, key)

    def add_flow(self, key, source, target):
        self.flows[key] = (source, target)
        self.incoming[target].append(key)
        self.outgoing[source].append(key)


def element_attr(element, path, name, default=""):
    child = element.find(path, NS)
    return child.get(name, default) if child is not None else default


def related_part(deck, source, rel_id, kind):
    folder, name = posixpath.split(source)
    path = f"{folder}/_rels/{name}.rels"
    for rel in ET.fromstring(deck.read(path)):
        if rel.get("Id") == rel_id and rel.get("Type", "").endswith("/" + kind):
            if rel.get("TargetMode") == "External":
                break
            target = unquote(rel.attrib["Target"])
            return posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
    raise ValueError(f"Missing internal {kind} relationship {rel_id}")


def read_slide(file, number):
    with ZipFile(file) as deck:
        main = "ppt/presentation.xml"
        slides = ET.fromstring(deck.read(main)).findall("p:sldIdLst/p:sldId", NS)
        if not 1 <= number <= len(slides):
            raise ValueError(f"Slide number must be in 1..{len(slides)}")
        rel_key = "{" + NS["r"] + "}id"
        path = related_part(deck, main, slides[number-1].attrib[rel_key], "slide")
        slide = ET.fromstring(deck.read(path))
        for tags in slide.findall("p:cSld/p:custDataLst/p:tags", NS):
            part = related_part(deck, path, tags.attrib[rel_key], "tags")
            for tag in ET.fromstring(deck.read(part)):
                if tag.get("name") == "BPMN_REFERENCE" and tag.get("val") == "YES":
                    raise ValueError("Reference slide. Select a process slide.")
        tree = slide.find("p:cSld/p:spTree", NS)
        if tree is None:
            raise ValueError("Missing PowerPoint shape tree")
        return tree


def endpoints(shape):
    base = "p:nvCxnSpPr/p:cNvCxnSpPr/a:"
    return (element_attr(shape, base + "stCxn", "id"),
            element_attr(shape, base + "endCxn", "id"))


def core_name(name):
    parts = name.split(":", 2)
    if len(parts) >= 2 and parts[0].upper() == "BPMN" and parts[1].upper() in CONTROL:
        return parts[1].upper()
    return ""


def shape_ref(shape_id, name):
    # The report header supplies the slide. Shape.Id is local to that slide.
    label = " ".join(name.split())
    return f"#{shape_id or '?'} {label}".rstrip()


def unique_key(name, shape_id, existing):
    if name not in existing:
        return name
    candidate = f"{name} (shape {shape_id})"
    while candidate in existing:
        candidate += "*"
    return candidate


def parse(tree, result):
    # The Selection Pane type identifies the node. The native numerical shape ID
    # resolves attachments even if a user duplicates a task or changes its title.
    graph = Graph()
    nodes = {}
    connectors = []
    ids = Counter(item.get("id") for item in tree.findall(".//p:cNvPr", NS))
    for shape in tree:
        tag = shape.tag.split("}")[-1]
        meta = shape.find("*/p:cNvPr", NS)
        if meta is None:
            continue
        name = meta.get("name", "")
        kind = core_name(name)
        shape_id = meta.get("id")
        if tag == "cxnSp":
            connectors.append((name, shape_id, endpoints(shape)))
        elif tag == "grpSp" and any(core_name(child.get("name", ""))
                                    for child in shape.findall(".//p:cNvPr", NS)):
            result.errors.append(f"E001  {shape_ref(shape_id, name)}  Ungroup the control nodes.")
        elif kind:
            if tag != "sp" or not shape_id or ids[shape_id] != 1:
                result.errors.append(f"E001  {shape_ref(shape_id, name)}  Ambiguous control node attachment.")
                continue
            label = name.split(":", 2)[-1] if name.count(":") >= 2 else ""
            key = label.strip() or f"#{shape_id}"
            key = unique_key(key, shape_id, graph.kinds)
            nodes[shape_id] = key
            graph.kinds[key] = kind
            graph.node_refs[key] = shape_ref(shape_id, label or kind)

    for name, shape_id, (begin, end) in connectors:
        declared = name.upper().startswith("BPMN:FLOW:")
        if not declared and (begin not in nodes or end not in nodes):
            continue
        label = name.split(":", 2)[-1] if declared else name
        ref = shape_ref(shape_id, label or "connector")
        if not shape_id or ids[shape_id] != 1:
            result.errors.append(f"E001  {ref}  Missing or duplicate connector ID.")
        elif begin in nodes and end in nodes:
            edge = unique_key(label or f"connector {shape_id}", shape_id, graph.flows)
            graph.add_flow(edge, nodes[begin], nodes[end])
            graph.flow_refs[edge] = ref
        else:
            broken = [side + (f" (#{key})" if key else "")
                      for side, key in (("source", begin), ("target", end)) if key not in nodes]
            result.errors.append(f"E004  {ref}  Unresolved " + " and ".join(broken) + ".")
    return graph


def reachable(graph, seeds, reverse=False):
    seen = set(seeds)
    pending = list(seeds)
    while pending:
        node = pending.pop()
        edges = graph.incoming[node] if reverse else graph.outgoing[node]
        for edge in edges:
            neighbor = graph.flows[edge][0 if reverse else 1]
            if neighbor not in seen:
                pending.append(neighbor)
                seen.add(neighbor)
    return seen


def short_list(items):
    def order(label):
        number = label.split(" ", 1)[0].removeprefix("#")
        return (int(number) if number.isdecimal() else 0, label)

    values = sorted(items, key=order)
    return ", ".join(values[:6]) + (f" (+{len(values)-6} more)" if len(values) > 6 else "")


def check_structure(graph, result):
    starts = [key for key, kind in graph.kinds.items() if kind == "START"]
    ends = [key for key, kind in graph.kinds.items() if kind == "END"]
    if len(starts) != 1:
        found = short_list(graph.node(n) for n in starts) if starts else "none"
        result.errors.append(f"E002  Expected one Start Event, found {found}.")
    if not ends:
        result.errors.append("E003  Missing End Event.")
    degrees = {"START": (0, 1), "END": (1, 0), "TASK": (1, 1)}
    control = set(graph.kinds)
    for key, kind in graph.kinds.items():
        incoming, outgoing = graph.incoming[key], graph.outgoing[key]
        counts = len(incoming), len(outgoing)
        if kind in degrees:
            for actual, expected, code, direction in zip(counts, degrees[kind], ("E006", "E007"), ("in", "out")):
                if actual != expected:
                    result.errors.append(f"{code}  {graph.node(key)}  Expected {expected} {direction}, found {actual}.")
        elif len(incoming) == 1 and len(outgoing) >= 2:
            targets = defaultdict(list)
            for edge in outgoing:
                targets[graph.flows[edge][1]].append(graph.flow(edge))
            for target, edges in targets.items():
                if len(edges) > 1:
                    result.warnings.append(
                        f"W002  {graph.node(key)}  Multiple routes to {graph.node(target)}: {short_list(edges)}.")
        elif not (len(incoming) >= 2 and len(outgoing) == 1):
            result.errors.append(f"E011  {graph.node(key)}  Found {counts[0]} in, {counts[1]} out. "
                                 "Expected 1 to many or many to 1.")
    result.summary = f"Model   {len(control)} control nodes, {len(graph.flows)} flows"
    gateways = []
    for kind in ("XOR", "OR", "AND"):
        group = [node for node in control if graph.kinds[node] == kind]
        if group:
            splits = sum(len(graph.outgoing[node]) > 1 for node in group)
            joins = sum(len(graph.incoming[node]) > 1 for node in group)
            gateways.append(f"{kind} {splits}/{joins}")
    if gateways:
        result.summary += "\nGateways (splits/joins)   " + ", ".join(gateways)
    valid_degrees = not result.errors
    if starts:
        unreachable = control - reachable(graph, starts)
        if unreachable:
            result.errors.append("E008  Unreachable from start: " + short_list(graph.node(n) for n in unreachable))
    if ends:
        trapped = control - reachable(graph, ends, True)
        if trapped:
            result.errors.append("E009  No path to an end: " + short_list(graph.node(n) for n in trapped))
    if valid_degrees:
        execute(graph, starts[0], control, result)


def upstream_flows(graph, join, inputs):
    """Flows with a path to these inputs that does not pass through the join."""
    seen = set(inputs)
    pending = list(inputs)
    while pending:
        source = graph.flows[pending.pop()][0]
        if source == join:
            continue
        for edge in graph.incoming[source]:
            if edge not in seen:
                seen.add(edge)
                pending.append(edge)
    return seen


def inclusive_ready(graph, node, occupied):
    # BPMN 2.0.2, Table 13.3. A token that can reach both a marked and
    # an empty input does not force this join to wait.
    incoming = set(graph.incoming[node])
    ready = incoming & occupied
    if not ready:
        return False
    if ready == incoming:
        return True
    toward_empty = upstream_flows(graph, node, incoming - ready)
    toward_ready = upstream_flows(graph, node, ready)
    return not (occupied & (toward_empty - toward_ready))


# A state is a sorted tuple of occupied flow IDs, repeated once per token.
def enabled_moves(graph, state):
    occupied = set(state)
    candidates = {graph.flows[edge][1] for edge in occupied}
    for node in sorted(candidates):
        incoming = graph.incoming[node]
        outgoing = graph.outgoing[node]
        kind = graph.kinds[node]
        if kind == "AND" and len(incoming) > 1:
            if occupied.issuperset(incoming):
                yield node, incoming, outgoing
        elif kind == "OR" and len(incoming) > 1:
            if inclusive_ready(graph, node, occupied):
                yield node, sorted(occupied.intersection(incoming)), outgoing
        elif kind in ("OR", "XOR") and len(outgoing) > 1:
            branches = sorted(outgoing)
            maximum = len(branches) if kind == "OR" else 1
            for size in range(1, maximum + 1):
                for chosen in combinations(branches, size):
                    yield node, incoming, chosen
        else:
            for edge in sorted(occupied.intersection(incoming)):
                yield node, [edge], outgoing


def fire(state, consumed, produced):
    remaining = list(state)
    for edge in consumed:
        remaining.remove(edge)
    remaining.extend(produced)
    return tuple(sorted(remaining))


def trace(parents, state, start):
    path = []
    while parents[state] is not None:
        state, action = parents[state]
        path.append(action)
    path.reverse()
    if len(path) > 7:
        path = ["..."] + path[-7:]
    return " > ".join(path) or start


def cycle_witness(arcs, allowed):
    # Iterative DFS. A back edge gives a reachable, repeatable firing sequence.
    finished = set()
    for root in arcs:
        if root not in allowed or root in finished:
            continue
        stack = [(root, iter(arcs[root]))]
        path = {root: 0}
        actions = []
        while stack:
            current, edges = stack[-1]
            for nxt, action in edges:
                if nxt not in allowed or nxt in finished:
                    continue
                if nxt in path:
                    loop = actions[path[nxt]:] + [action]
                    return " > ".join(loop[:7]) + (" > ..." if len(loop) > 7 else "")
                path[nxt] = len(stack)
                actions.append(action)
                stack.append((nxt, iter(arcs[nxt])))
                break
            else:
                del path[current]
                finished.add(current)
                stack.pop()
                if actions:
                    actions.pop()
    return ""


def growth_witness(parents, state, nxt):
    # A strict multiset increase over an ancestor proves pumpable growth.
    # Limit the lookback. Longer paths remain subject to the exploration caps.
    counts = Counter(nxt)
    for _ in range(128):
        if len(state) < len(nxt) and Counter(state) <= counts:
            return True
        if parents[state] is None:
            break
        state = parents[state][0]
    return False


def concurrency_checks(graph, state, findings):
    counts = Counter(state)
    for edge, count in counts.items():
        if count > 1:
            findings.setdefault(("tokens", edge), f"W101  {graph.flow(edge)}  {count} live tokens on this flow.")
    for node in sorted({graph.flows[edge][1] for edge in counts}):
        kind = graph.kinds[node]
        if kind == "XOR" and len(graph.incoming[node]) > 1:
            if sum(counts[edge] for edge in graph.incoming[node]) > 1:
                arrivals = short_list(graph.flow(e) for e in graph.incoming[node] if counts[e])
                findings.setdefault(("merge", node),
                                    f"W102  {graph.node(node)}  XOR Join passes concurrent arrivals "
                                    f"independently. Inputs: {arrivals}.")


def describe_deadlock(graph, state):
    blocked = sorted({graph.flows[edge][1] for edge in state})
    waits = []
    for node in blocked:
        missing = set(graph.incoming[node]) - set(state)
        waits.append(f"{graph.node(node)} waits for {short_list(graph.flow(e) for e in missing)}")
    return "\n      ".join(waits[:3]) + (f" (+{len(waits)-3} more)" if len(waits) > 3 else "")


def execute(graph, start, control, result):
    initial = tuple(graph.outgoing[start])
    pending = deque([initial])
    parents = {initial: None}
    arcs = {}
    predecessors = defaultdict(list)
    fired = {start}
    traversed = set(initial)
    findings = {}
    deadlocks = []
    steps = 0
    peak = 1

    # Inclusive joins have nonlocal enabling rules. Adding tokens may disable
    # a firing, so the ancestor-growth proof applies only without those joins.
    monotone = not any(graph.kinds[n] == "OR" and len(graph.incoming[n]) > 1 for n in control)
    while pending and not result.incomplete:
        state = pending.popleft()
        arcs[state] = []
        concurrency_checks(graph, state, findings)
        for node, consumed, produced in enabled_moves(graph, state):
            action = graph.node(node)
            if graph.kinds[node] in ("XOR", "OR") and len(graph.outgoing[node]) > 1:
                action += "/" + "+".join(graph.flow(e) for e in produced)
            if steps >= LIMIT_STEPS:
                result.incomplete = f"Reached {LIMIT_STEPS} transitions before {action}."
                break
            nxt = fire(state, consumed, produced)
            fired.add(node)
            traversed.update(produced)
            steps += 1
            peak = max(peak, len(nxt))
            if monotone and len(nxt) > len(state) and growth_witness(parents, state, nxt):
                path = trace(parents, state, graph.node(start))
                result.errors.append(f"E105  Unbounded token growth at {action}.\n      Path: {path} > {action}")
                result.incomplete = "Stopped at a repeatable token increase."
                break
            if len(nxt) > LIMIT_TOKENS:
                result.incomplete = f"Exceeded {LIMIT_TOKENS} live tokens after {action}."
                break
            if nxt not in parents:
                if len(parents) >= LIMIT_STATES:
                    result.incomplete = f"Reached {LIMIT_STATES} states at {action}."
                    break
                parents[nxt] = (state, action)
                pending.append(nxt)
            arcs[state].append((nxt, action))
            predecessors[nxt].append(state)
        if state and not arcs[state] and not result.incomplete:
            deadlocks.append(state)

    peak_text = "token" if peak == 1 else "tokens"
    result.execution = f"{len(parents)} states, {steps} transitions, peak {peak} {peak_text}."
    if deadlocks:
        stuck = deadlocks[0]
        result.errors.append(f"E101  Deadlocked states: {len(deadlocks)}. First example\n"
                             f"      {describe_deadlock(graph, stuck)}\n"
                             f"      Path: {trace(parents, stuck, graph.node(start))}")
    result.warnings.extend(findings.values())
    if result.incomplete:
        return

    can_finish = set()
    pending = deque([()] if () in parents else [])
    while pending:
        state = pending.popleft()
        if state not in can_finish:
            can_finish.add(state)
            pending.extend(predecessors[state])
    trapped = parents.keys() - can_finish
    if trapped:
        example = deadlocks[0] if deadlocks else next(m for m in parents if m in trapped)
        flows = short_list(graph.flow(e) for e in set(example))
        result.errors.append(f"E102  {len(trapped)} of {len(parents)} states cannot complete.\n"
                             f"      Occupied flows in one such state: {flows}")
    forced_loop = cycle_witness(arcs, trapped)
    if forced_loop:
        result.errors.append(f"E103  Repeatable loop with no path to completion\n      {forced_loop}")
    optional_loop = cycle_witness(arcs, can_finish)
    if optional_loop:
        result.warnings.append(f"W104  Loop can repeat forever despite an exit\n      {optional_loop}")
    # These conclusions require the entire reachable state graph.
    all_finish = not (deadlocks or forced_loop or optional_loop)
    safe = not any(key[0] == "tokens" for key in findings)
    result.properties = (
        f"Completion   Possible from every state: {'yes' if not trapped else 'no'}. "
        f"Every run finishes: {'yes' if all_finish else 'no'}.\n"
        f"Coverage   {len(fired)}/{len(control)} nodes fired, "
        f"{len(traversed)}/{len(graph.flows)} flows used. "
        f"At most one token per flow: {'yes' if safe else 'no'}."
    )
    if control - fired:
        result.errors.append("E104  Never fired: " + short_list(graph.node(n) for n in control - fired))
    if graph.flows.keys() - traversed:
        unused = short_list(graph.flow(e) for e in graph.flows.keys() - traversed)
        result.errors.append("E106  Unused flows: " + unused)


def check(file, number):
    result = Result()
    try:
        tree = read_slide(file, number)
        graph = parse(tree, result)
        check_structure(graph, result)
    except (BadZipFile, ET.ParseError, ValueError, KeyError, OSError, RuntimeError, EOFError) as exc:
        result.errors.append(f"Input error   {exc}")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Completion means all active tokens are consumed. Branch conditions, "
               "data and time are outside the model. See README.md for the scope.",
    )
    parser.add_argument("file", type=Path, help="path to a saved .pptx or .pptm")
    parser.add_argument("slide", type=int, help="one-based slide number in presentation order")
    args = parser.parse_args(argv)
    if args.file.suffix.lower() not in {".pptm", ".pptx"}:
        parser.error("Supply a .pptx or .pptm file.")
    result = check(args.file, args.slide)
    # Redirected console output may use a legacy code page.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    print(result.report(args.file, args.slide), end="")
    return {"PASS": 0, "FAIL": 1, "WARN": 3, "INCOMPLETE": 4}[result.status]


if __name__ == "__main__":
    sys.exit(main())
