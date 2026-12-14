"""Check each selected workflow slide in a saved PowerPoint presentation."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
import posixpath
import re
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
        heading = f"{self.status}   {file.name}"
        if number is not None:
            label = "Slides" if "-" in str(number) else "Slide"
            heading += f"   {label} {number}"
        lines = [heading]
        if self.summary:
            lines.append(self.summary)
        if self.execution:
            coverage = "PARTIAL" if self.incomplete else "COMPLETE"
            lines.append(f"Search   {coverage}   {self.execution}")
        else:
            reason = "Fix the diagram errors below." if self.summary else "Check the input below."
            lines.append(f"Search   SKIPPED   {reason}")
        if self.properties:
            lines.append(self.properties)
        if self.incomplete:
            lines.append("Search stopped   " + self.incomplete)
        if any(e.startswith("E004 ") for e in self.errors):
            lines.append("Check E004 first. The checker excludes those connectors from counts and paths.")
        for label, items in (("Errors", self.errors), ("Warnings", self.warnings)):
            if items:
                lines.extend(["", f"{label} ({len(items)})", *items[:10]])
                if len(items) > 10:
                    lines.append(f"Showing the first 10 of {len(items)} {label.lower()}.")
        if self.execution:
            if self.errors or self.warnings:
                lines.append("")
            lines.append("Scope   One process instance. Branch conditions ignored. The process finishes when no tokens remain.")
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


def related_parts(deck, source, kind):
    folder, name = posixpath.split(source)
    path = f"{folder}/_rels/{name}.rels"
    parts = {}
    for rel in ET.fromstring(deck.read(path)):
        if rel.get("Type", "").endswith("/" + kind) and rel.get("TargetMode") != "External":
            target = unquote(rel.get("Target", ""))
            if target:
                parts[rel.get("Id")] = posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
    return parts


def related_part(parts, element, kind):
    rel_id = element.attrib["{" + NS["r"] + "}id"]
    if rel_id not in parts:
        raise ValueError(f"PowerPoint file has a broken link to the {kind} ({rel_id}). Save a new copy.")
    return parts[rel_id]


def read_slide(deck, slide_id, paths):
    path = related_part(paths, slide_id, "slide")
    slide = ET.fromstring(deck.read(path))
    for tags in slide.findall("p:cSld/p:custDataLst/p:tags", NS):
        part = related_part(related_parts(deck, path, "tags"), tags, "slide tags")
        for tag in ET.fromstring(deck.read(part)):
            if tag.get("name") == "BPMN_REFERENCE" and tag.get("val") == "YES":
                raise ValueError("Reference slide. Choose a slide with a workflow.")
    tree = slide.find("p:cSld/p:spTree", NS)
    if tree is None:
        raise ValueError("The saved slide has no PowerPoint shape list. Save a new copy.")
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


def id_problem(shape_id):
    if not shape_id:
        return "PowerPoint shape ID is missing."
    return "Duplicate PowerPoint shape ID on this slide."


def connection_problem(begin, end, nodes, ids):
    # A missing attachment and a saved reference to the wrong object need
    # different repairs. Do not infer connections from arrowheads or position.
    if not begin and not end:
        return "Neither end of the connector is attached to a shape."
    problems = []
    for side, key in (("start", begin), ("end", end)):
        if key in nodes:
            continue
        if not key:
            detail = "is not attached to a shape"
        elif not ids[key]:
            detail = f"refers to missing shape #{key}"
        elif ids[key] > 1:
            detail = f"refers to duplicate shape ID #{key}"
        else:
            detail = f"is attached to #{key}, which the checker cannot use as a process shape"
        problems.append(f"Connector {side} {detail}.")
    return " ".join(problems)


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
            result.errors.append(f"E001  {shape_ref(shape_id, name)}  Ungroup these shapes in PowerPoint.")
        elif kind:
            if tag != "sp" or not shape_id or ids[shape_id] != 1:
                reason = ("Use a PowerPoint shape for this process element."
                          if tag != "sp" else id_problem(shape_id))
                result.errors.append(f"E001  {shape_ref(shape_id, name)}  {reason}")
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
            result.errors.append(f"E001  {ref}  {id_problem(shape_id)}")
        elif begin in nodes and end in nodes:
            edge = unique_key(label or f"connector {shape_id}", shape_id, graph.flows)
            graph.add_flow(edge, nodes[begin], nodes[end])
            graph.flow_refs[edge] = ref
        else:
            result.errors.append(f"E004  {ref}  {connection_problem(begin, end, nodes, ids)}")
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


def counted(number, noun):
    return f"{number} {noun}" + ("" if number == 1 else "s")


def check_structure(graph, result):
    starts = [key for key, kind in graph.kinds.items() if kind == "START"]
    ends = [key for key, kind in graph.kinds.items() if kind == "END"]
    if not starts:
        result.errors.append("E002  No Start event found. Name one shape BPMN:START:start in the Selection Pane.")
    elif len(starts) > 1:
        found = short_list(graph.node(n) for n in starts)
        result.errors.append(f"E002  Keep exactly one Start event. Found {len(starts)}: {found}.")
    if not ends:
        result.errors.append("E003  No End event found. Name at least one shape BPMN:END:finish in the Selection Pane.")
    titles = {"START": "Start event", "END": "End event", "TASK": "Task"}
    degrees = {"START": (0, 1), "END": (1, 0), "TASK": (1, 1)}
    gateway_counts = defaultdict(Counter)
    control = set(graph.kinds)
    for key, kind in graph.kinds.items():
        incoming, outgoing = graph.incoming[key], graph.outgoing[key]
        counts = len(incoming), len(outgoing)
        if kind in degrees:
            for edges, expected, code, direction in zip(
                    (incoming, outgoing), degrees[kind], ("E006", "E007"), ("incoming", "outgoing")):
                if len(edges) != expected:
                    rule = (f"needs exactly one {direction} connector" if expected else
                            f"cannot have {direction} connectors")
                    attached = short_list(graph.flow(e) for e in edges)
                    detail = f" ({attached})" if edges else ""
                    result.errors.append(f"{code}  {graph.node(key)}  {titles[kind]} {rule}. "
                                         f"Found {len(edges)}{detail}.")
        elif len(incoming) == 1 and len(outgoing) >= 2:
            gateway_counts[kind]["split"] += 1
            targets = defaultdict(list)
            for edge in outgoing:
                targets[graph.flows[edge][1]].append(graph.flow(edge))
            for target, edges in targets.items():
                if len(edges) > 1:
                    result.warnings.append(
                        f"W002  {graph.node(key)}  These connectors all lead to {graph.node(target)}: {short_list(edges)}.")
        elif len(incoming) >= 2 and len(outgoing) == 1:
            gateway_counts[kind]["join"] += 1
        else:
            gateway_counts[kind]["invalid"] += 1
            result.errors.append(f"E011  {graph.node(key)}  {kind} gateway connectors: {counts[0]} incoming, "
                                 f"{counts[1]} outgoing.\n"
                                 "      Split: 1 incoming, 2 or more outgoing. Join: 2 or more incoming, 1 outgoing.")
    result.summary = (f"Diagram   {counted(len(control), 'process shape')}, "
                      f"{counted(len(graph.flows), 'connector')}")
    gateways = []
    for kind in ("XOR", "OR", "AND"):
        if kind in gateway_counts:
            counts = gateway_counts[kind]
            splits, joins, invalid = counts["split"], counts["join"], counts["invalid"]
            detail = f"{kind}: {counted(splits, 'split')}, {counted(joins, 'join')}"
            gateways.append(detail + (f", {invalid} invalid" if invalid else ""))
    if gateways:
        result.summary += "\nGateways   " + "   ".join(gateways)
    valid_degrees = not result.errors
    if starts:
        unreachable = control - reachable(graph, starts)
        if unreachable:
            names = short_list(graph.node(n) for n in unreachable)
            result.errors.append(f"E008  No connector path from a Start event: {names}")
    if ends:
        trapped = control - reachable(graph, ends, True)
        if trapped:
            names = short_list(graph.node(n) for n in trapped)
            result.errors.append(f"E009  No connector path to an End event: {names}")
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
            findings.setdefault(("tokens", edge), f"W101  {graph.flow(edge)}  This connector can carry {count} tokens at once.")
    for node in sorted({graph.flows[edge][1] for edge in counts}):
        kind = graph.kinds[node]
        if kind == "XOR" and len(graph.incoming[node]) > 1:
            if sum(counts[edge] for edge in graph.incoming[node]) > 1:
                arrivals = short_list(graph.flow(e) for e in graph.incoming[node] if counts[e])
                findings.setdefault(("merge", node),
                                    f"W102  {graph.node(node)}  Multiple tokens are waiting at this XOR join. "
                                    f"It passes each token separately.\n      Incoming connectors with tokens: {arrivals}")


def describe_deadlock(graph, state):
    blocked = sorted({graph.flows[edge][1] for edge in state})
    waits = []
    for node in blocked[:3]:
        missing = set(graph.incoming[node]) - set(state)
        kind = graph.kinds[node]
        inputs = short_list(graph.flow(e) for e in missing)
        if kind == "AND":
            waits.append(f"AND join {graph.node(node)} needs a token on {inputs}.")
        else:
            waits.append(f"OR join {graph.node(node)} is waiting. Empty incoming connectors: {inputs}.")
    return "\n      ".join(waits) + (f" (+{len(blocked)-3} more)" if len(blocked) > 3 else "")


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
                action += " [via " + ", ".join(graph.flow(e) for e in produced) + "]"
            if steps >= LIMIT_STEPS:
                result.incomplete = f"Transition limit ({LIMIT_STEPS}) reached before executing {action}."
                break
            nxt = fire(state, consumed, produced)
            fired.add(node)
            traversed.update(produced)
            steps += 1
            peak = max(peak, len(nxt))
            if monotone and len(nxt) > len(state) and growth_witness(parents, state, nxt):
                path = trace(parents, state, graph.node(start))
                result.errors.append("E105  Repeating a loop can increase the token count without limit."
                                     f"\n      Steps: {path} > {action}")
                result.incomplete = "Unbounded token growth proven (E105)."
                break
            if len(nxt) > LIMIT_TOKENS:
                result.incomplete = f"Token limit ({LIMIT_TOKENS}) exceeded after executing {action}."
                break
            if nxt not in parents:
                if len(parents) >= LIMIT_STATES:
                    result.incomplete = f"State limit ({LIMIT_STATES}) reached while executing {action}."
                    break
                parents[nxt] = (state, action)
                pending.append(nxt)
            arcs[state].append((nxt, action))
            predecessors[nxt].append(state)
        if state and not arcs[state] and not result.incomplete:
            deadlocks.append(state)

    result.execution = (f"{counted(len(parents), 'state')}, {counted(steps, 'transition')}, "
                        f"peak {counted(peak, 'token')}.")
    if deadlocks:
        stuck = deadlocks[0]
        result.errors.append(f"E101  Deadlock in {counted(len(deadlocks), 'state')}. "
                             "Tokens remain but no process shape can execute.\n"
                             f"      First deadlock: {describe_deadlock(graph, stuck)}\n"
                             f"      Steps: {trace(parents, stuck, graph.node(start))}")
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
        result.errors.append(f"E102  The process cannot finish from {len(trapped)} of {counted(len(parents), 'state')}.\n"
                             f"      Connectors with tokens in one such state: {flows}")
    forced_loop = cycle_witness(arcs, trapped)
    if forced_loop:
        result.errors.append("E103  This loop can repeat forever. Once it starts, the process cannot finish."
                             f"\n      {forced_loop}")
    optional_loop = cycle_witness(arcs, can_finish)
    if optional_loop:
        result.warnings.append("W104  This loop can repeat forever. The process can also leave the loop and finish."
                               f"\n      {optional_loop}")
    # These conclusions require the entire reachable state graph.
    all_finish = not (deadlocks or forced_loop or optional_loop)
    safe = not any(key[0] == "tokens" for key in findings)
    result.properties = (
        f"Completion   Can finish from every state: {'yes' if not trapped else 'no'}. "
        f"Every run finishes: {'yes' if all_finish else 'no'}.\n"
        f"Coverage   {len(fired)}/{len(control)} process shapes executed, "
        f"{len(traversed)}/{len(graph.flows)} connectors used.\n"
        f"Tokens   At most one token per connector at a time: {'yes' if safe else 'no'}."
    )
    if control - fired:
        result.errors.append("E104  Process shapes that never execute: " + short_list(graph.node(n) for n in control - fired))
    if graph.flows.keys() - traversed:
        unused = short_list(graph.flow(e) for e in graph.flows.keys() - traversed)
        result.errors.append("E106  Connectors that never carry a token: " + unused)


INPUT_ERRORS = (OSError, BadZipFile, ET.ParseError, KeyError, RuntimeError, ValueError)
# In descending priority, independent of the numeric exit codes.
EXIT_CODES = {"FAIL": 1, "INCOMPLETE": 4, "WARN": 3, "PASS": 0}


def input_error(file, exc):
    if isinstance(exc, FileNotFoundError):
        message = f"File not found: {file}"
    elif isinstance(exc, IsADirectoryError):
        message = f"Choose a PowerPoint file instead of a folder: {file}"
    elif isinstance(exc, PermissionError):
        message = f"Cannot read {file}. Check file permissions."
    elif isinstance(exc, OSError):
        message = f"Cannot open {file}. {exc.strerror or 'Check the file path.'}"
    elif isinstance(exc, ValueError):
        message = str(exc)
    else:
        message = ("Cannot read the PowerPoint file structure. "
                   "Open the presentation in PowerPoint and save a new, unencrypted copy.")
    return Result(errors=[f"Input error   {message}"])


def merge_ranges(ranges):
    merged = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
        else:
            merged.append((first, last))
    return merged


def slide_ranges(value):
    ranges = []
    for item in value.split(","):
        match = re.fullmatch(r"([0-9]+)(?:\s*-\s*([0-9]+))?", item.strip())
        if not match:
            raise argparse.ArgumentTypeError("Use slide numbers or ranges separated by commas, e.g. 1-5,8,14.")
        first = int(match[1])
        last = int(match[2]) if match[2] else first
        if first < 1 or last < 1:
            raise argparse.ArgumentTypeError("PowerPoint slide numbers start at 1.")
        if last < first:
            raise argparse.ArgumentTypeError(f"Slide range {first}-{last} is reversed. Use {last}-{first}.")
        ranges.append((first, last))
    return merge_ranges(ranges)


def range_label(first, last):
    return str(first) if first == last else f"{first}-{last}"


def check_slides(file, ranges):
    """Open the presentation once. Expand only the part of each range in the file."""
    try:
        with ZipFile(file) as deck:
            main = "ppt/presentation.xml"
            slides = ET.fromstring(deck.read(main)).findall("p:sldIdLst/p:sldId", NS)
            if not slides:
                raise ValueError("The presentation has no slides.")
            paths = related_parts(deck, main, "slide")
            valid = "slide 1" if len(slides) == 1 else f"slides 1 to {len(slides)}"
            outside = Result(errors=[f"Input error   Slide number out of range. Choose {valid}."])
            for first, last in ranges:
                if first < 1:
                    yield first, min(last, 0), outside
                for number in range(max(first, 1), min(last, len(slides)) + 1):
                    result = Result()
                    try:
                        tree = read_slide(deck, slides[number - 1], paths)
                        graph = parse(tree, result)
                        check_structure(graph, result)
                    except INPUT_ERRORS as exc:
                        result = input_error(file, exc)
                    yield number, number, result
                if last > len(slides):
                    yield max(first, len(slides) + 1), last, outside
    except INPUT_ERRORS as exc:
        yield None, None, input_error(file, exc)


def check(file, number):
    (_, _, result), = check_slides(file, [(number, number)])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        usage="%(prog)s FILE SLIDES",
        description=__doc__,
        epilog="Save the presentation first. The checker reads process shapes and attached "
               "connectors. It ignores branch conditions. See README.md for examples.",
    )
    parser.add_argument("file", type=Path, help="path to a saved .pptx or .pptm")
    parser.add_argument("slides", type=slide_ranges,
                        help="slide numbers and inclusive ranges, e.g. 4 or 3-5,8,10-11. "
                             "Each slide is checked once in presentation order.")
    args = parser.parse_args(argv)
    if args.file.suffix.lower() not in {".pptm", ".pptx"}:
        parser.error("Choose a PowerPoint presentation saved as .pptx or .pptm.")
    # Redirected console output may use a legacy code page.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    separator = "-" * 64
    outcomes = defaultdict(list)
    for first, last, result in check_slides(args.file, args.slides):
        if first is None:
            print(result.report(args.file, None), end="")
            return EXIT_CODES["FAIL"]
        if outcomes:
            print("\n" + separator)
        print(result.report(args.file, range_label(first, last)), end="", flush=True)
        outcomes[result.status].append((first, last))

    if len(args.slides) > 1 or args.slides[0][0] != args.slides[0][1]:
        print("\n" + separator)
        print("Summary by slide")
        for status in EXIT_CODES:
            if status in outcomes:
                numbers = ",".join(range_label(a, b) for a, b in merge_ranges(outcomes[status]))
                print(f"{status}   {numbers}")
    return next(code for status, code in EXIT_CODES.items() if status in outcomes)


if __name__ == "__main__":
    sys.exit(main())
