"""Run with python -B -m unittest -v test_bpmn in the project folder."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import check_bpmn as checker

ROOT = Path(__file__).resolve().parent
DECK = ROOT / "bpmn-powerpoint.pptx"


def evaluate(nodes, edges):
    graph = checker.Graph(kinds=nodes)
    for index, (source, target) in enumerate(edges):
        graph.add_flow(f"f{index}", source, target)
    result = checker.Result()
    checker.check_structure(graph, result)
    return result


def codes(result):
    return {item.split()[0] for item in result.errors + result.warnings}


def branch_graph(split, join, size=2):
    nodes = {"start": "START", "split": split, "join": join, "end": "END"}
    edges = [("start", "split"), ("join", "end")]
    for number in range(size):
        task = f"task{number}"
        nodes[task] = "TASK"
        edges.extend([("split", task), (task, "join")])
    return evaluate(nodes, edges)


class ExecutionTests(unittest.TestCase):
    def test_gateway_combinations(self):
        for split, join in product(("XOR", "OR", "AND"), repeat=2):
            with self.subTest(split=split, join=join):
                result = branch_graph(split, join)
                if join == "AND" and split != "AND":
                    self.assertIn("E101", codes(result))
                    self.assertIn("E102", codes(result))
                    self.assertEqual("E104" in codes(result), split == "XOR")
                elif join == "XOR" and split != "XOR":
                    self.assertEqual(codes(result), {"W101", "W102"})
                else:
                    self.assertEqual(result.status, "PASS", result)
                if split == "OR":
                    self.assertIn("peak 2 tokens", result.execution)

    def test_three_way_or_split(self):
        graph = checker.Graph(kinds={"split": "OR"})
        graph.add_flow("in", "before", "split")
        for edge in "abc":
            graph.add_flow(edge, "split", edge)
        routes = {tuple(out) for _, _, out in checker.enabled_moves(graph, ("in",))}
        self.assertEqual(routes, {tuple(x) for x in ["a", "b", "c", "ab", "ac", "bc", "abc"]})
        self.assertEqual(branch_graph("OR", "OR", 3).status, "PASS")

    def test_inclusive_join_path_rule(self):
        graph = checker.Graph()
        graph.add_flow("a", "left", "join")
        graph.add_flow("b", "right", "join")
        graph.add_flow("busy", "split", "right")
        graph.add_flow("either", "start", "split")
        graph.add_flow("alternate", "split", "left")
        graph.add_flow("after", "join", "split")
        self.assertTrue(checker.inclusive_ready(graph, "join", {"a"}))
        self.assertFalse(checker.inclusive_ready(graph, "join", {"a", "busy"}))
        self.assertTrue(checker.inclusive_ready(graph, "join", {"a", "either"}))
        self.assertTrue(checker.inclusive_ready(graph, "join", {"a", "b"}))

    def test_join_does_not_count_two_tokens_on_one_input_as_two_inputs(self):
        graph = checker.Graph(kinds={"join": "AND"})
        graph.add_flow("a", "left", "join")
        graph.add_flow("b", "right", "join")
        graph.add_flow("c", "join", "end")
        self.assertFalse(list(checker.enabled_moves(graph, ("a", "a"))))
        _, consumed, produced = next(checker.enabled_moves(graph, ("a", "a", "b")))
        self.assertEqual(checker.fire(("a", "a", "b"), consumed, produced), ("a", "c"))

    def test_loop_with_exit(self):
        result = evaluate({"s": "START", "j": "XOR", "x": "XOR", "t": "TASK", "e": "END"},
                          [("s", "j"), ("j", "x"), ("x", "e"), ("x", "t"), ("t", "j")])
        self.assertEqual(codes(result), {"W104"})
        self.assertIn("Can finish from every state: yes", result.properties)
        self.assertIn("Every run finishes: no", result.properties)

    def test_loop_without_exit(self):
        result = evaluate({"s": "START", "x": "XOR", "j": "XOR", "t": "TASK", "e": "END"},
                          [("s", "x"), ("x", "e"), ("x", "j"), ("j", "t"), ("t", "j")])
        self.assertEqual(codes(result), {"E009", "E102", "E103"})

    def test_disconnected_cycle(self):
        result = evaluate({"s": "START", "t": "TASK", "e": "END"}, [("s", "e"), ("t", "t")])
        self.assertEqual(codes(result), {"E008", "E009", "E104", "E106"})

    def test_unbounded_growth(self):
        result = evaluate({"s": "START", "j": "XOR", "x": "AND", "e": "END"},
                          [("s", "j"), ("j", "x"), ("x", "j"), ("x", "e")])
        self.assertIn("E105", codes(result))
        self.assertEqual(result.status, "FAIL")

    def test_redundant_routes(self):
        result = evaluate({"s": "START", "x": "XOR", "j": "XOR", "e": "END"},
                          [("s", "x"), ("x", "j"), ("x", "j"), ("j", "e")])
        self.assertEqual(codes(result), {"W002"})

    def test_invalid_gateway_and_task_degrees(self):
        for kind in ("XOR", "OR", "AND"):
            result = evaluate({"s": "START", "g": kind, "e": "END"}, [("s", "g"), ("g", "e")])
            self.assertEqual(codes(result), {"E011"})
        result = evaluate({"s": "START", "t": "TASK", "e": "END"}, [("s", "e")])
        self.assertEqual(codes(result), {"E006", "E007", "E008", "E009"})

    def test_limits_cannot_pass(self):
        for setting in ("LIMIT_STATES", "LIMIT_STEPS", "LIMIT_TOKENS"):
            with patch.object(checker, setting, 1):
                result = branch_graph("OR", "OR", 3)
                self.assertEqual(result.status, "INCOMPLETE")
                self.assertFalse(result.errors)
                self.assertFalse(result.properties)
                self.assertIn("PARTIAL", result.report(DECK, 1))

    def test_parallel_ends(self):
        result = evaluate({"s": "START", "x": "AND", "a": "END", "b": "END"},
                          [("s", "x"), ("x", "a"), ("x", "b")])
        self.assertEqual(result.status, "PASS")
        self.assertIn("Every run finishes: yes", result.properties)
        self.assertIn("one token per connector at a time: yes", result.properties)
        self.assertIn("peak 2 tokens", result.execution)

    def test_completion_and_safeness_are_independent(self):
        result = branch_graph("AND", "XOR")
        self.assertIn("Every run finishes: yes", result.properties)
        self.assertIn("one token per connector at a time: no", result.properties)
        self.assertEqual(result.status, "WARN")

    def test_missing_boundaries(self):
        self.assertEqual(codes(evaluate({}, [])), {"E002", "E003"})
        result = evaluate({"s": "START", "t": "START", "e": "END"}, [("s", "e"), ("t", "e")])
        self.assertEqual(codes(result), {"E002", "E006"})
        self.assertIn("SKIPPED", result.report(DECK, 1))

    def test_partial_with_proven_error(self):
        with patch.object(checker, "LIMIT_STEPS", 1):
            result = evaluate({"s": "START", "t": "TASK", "e": "END", "d": "TASK"},
                              [("s", "t"), ("t", "e"), ("d", "d")])
        self.assertEqual(result.status, "FAIL")
        self.assertTrue(result.incomplete)
        self.assertEqual(codes(result), {"E008", "E009"})
        self.assertFalse(result.properties)

    def test_trapped_branch_with_successful_alternative(self):
        # Slide 6 topology at the time of the audit.
        result = evaluate({"s": "START", "m": "TASK", "x": "XOR", "q": "TASK",
                           "a": "TASK", "j": "AND", "b": "TASK", "y": "XOR", "e": "END"},
                          ["sm", "mx", "xq", "qy", "xj", "xa", "aj", "jb", "by", "ye"])
        self.assertEqual(codes(result), {"E101", "E102", "E104", "E106"})
        self.assertIn("Deadlock in 2 states", result.errors[0])
        self.assertIn("3 of 9 states", result.errors[1])
        self.assertIn("Can finish from every state: no", result.properties)

    def test_or_join_stops_reverse_search_at_join(self):
        graph = checker.Graph()
        graph.add_flow("ready", "one", "join")
        graph.add_flow("missing", "two", "join")
        graph.add_flow("out", "join", "two")
        self.assertEqual(checker.upstream_flows(graph, "join", {"missing"}), {"missing", "out"})
        self.assertTrue(checker.inclusive_ready(graph, "join", {"ready"}))

    def test_growth_requires_strict_multiset_cover(self):
        # Equal totals, missing multiplicity and a pure relocation are insufficient.
        start = ("a", "a", "b")
        parents = {start: None}
        for outcome in (start, ("a", "b", "b", "c"), ("a", "a", "c", "d")):
            self.assertFalse(checker.growth_witness(parents, start, outcome))
        self.assertTrue(checker.growth_witness(parents, start, start + ("c",)))

    def test_growth_lookback_boundary(self):
        # Each trip around the loop can leave one extra token waiting at End.
        for tasks, expected in ((126, "FAIL"), (127, "INCOMPLETE")):
            with self.subTest(loop_length=tasks + 2):
                nodes = {"s": "START", "j": "XOR", "split": "AND", "e": "END"}
                chain = [f"t{i}" for i in range(tasks)]
                nodes.update(dict.fromkeys(chain, "TASK"))
                path = ["j", *chain, "split", "j"]
                edges = [("s", "j"), ("split", "e"), *zip(path, path[1:])]
                with patch.object(checker, "LIMIT_TOKENS", 3):
                    result = evaluate(nodes, edges)
                self.assertEqual(result.status, expected)
                self.assertEqual("E105" in codes(result), expected == "FAIL")
                self.assertTrue(result.incomplete)
                self.assertFalse(result.properties)

    def test_bounded_fork_above_token_limit(self):
        with patch.object(checker, "LIMIT_TOKENS", 2):
            result = branch_graph("AND", "AND", 3)
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertNotIn("E105", codes(result))
        self.assertEqual(branch_graph("AND", "AND", 3).status, "PASS")

    def test_inclusive_join_can_be_disabled_by_an_added_token(self):
        graph = checker.Graph(kinds={"start": "START", "split": "OR", "join": "OR",
                                     "right": "TASK", "end": "END"})
        graph.add_flow("in", "start", "split")
        graph.add_flow("left-ready", "split", "join")
        graph.add_flow("right-busy", "split", "right")
        graph.add_flow("right-ready", "right", "join")
        graph.add_flow("out", "join", "end")
        initial = ("in",)
        successors = {checker.fire(initial, take, give)
                      for _, take, give in checker.enabled_moves(graph, initial)}
        self.assertIn(("left-ready",), successors)
        self.assertIn(("left-ready", "right-busy"), successors)
        for state in successors:
            enabled = {node for node, _, _ in checker.enabled_moves(graph, state)}
            self.assertEqual(enabled, {"right"} if "right-busy" in state else {"join"})

    def test_or_join_growth_guard(self):
        # A parallel loop can grow here. The local proof is disabled with an OR join.
        with patch.object(checker, "LIMIT_TOKENS", 3):
            result = evaluate({"s": "START", "j": "OR", "x": "AND", "e": "END"},
                              ["sj", "jx", "xj", "xe"])
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertNotIn("E105", codes(result))


def example_tree(join="OR"):
    tree = ET.Element("p:spTree", {"xmlns:p": checker.NS["p"], "xmlns:a": checker.NS["a"]})
    nodes = ["START:s", "OR:x", "TASK:a", "TASK:b", join + ":j", "END:e"]
    for index, node in enumerate(nodes, 1):
        shape = ET.SubElement(tree, "p:sp")
        props = ET.SubElement(shape, "p:nvSpPr")
        ET.SubElement(props, "p:cNvPr", id=str(index), name="BPMN:" + node)
    for index, (source, target) in enumerate(["12", "23", "24", "35", "45", "56"], 7):
        props = ET.SubElement(ET.SubElement(tree, "p:cxnSp"), "p:nvCxnSpPr")
        ET.SubElement(props, "p:cNvPr", id=str(index), name="Arrow")
        ends = ET.SubElement(props, "p:cNvCxnSpPr")
        ET.SubElement(ends, "a:stCxn", id=source)
        ET.SubElement(ends, "a:endCxn", id=target)
    return ET.fromstring(ET.tostring(tree))


def sample_file(file, join="OR"):
    # Minimal OOXML parts. Page one resolves to slide4.xml. Page two has a reference tag.
    ns = checker.NS
    with ZipFile(file, "w") as dest:
        dest.writestr("ppt/presentation.xml", f"""
            <p:presentation xmlns:p="{ns['p']}" xmlns:r="{ns['r']}">
            <p:sldIdLst><p:sldId r:id="a"/><p:sldId r:id="b"/></p:sldIdLst></p:presentation>""")
        dest.writestr("ppt/_rels/presentation.xml.rels", """
            <Relationships><Relationship Id="a" Type="r/slide" Target="slides/slide4.xml"/>
            <Relationship Id="b" Type="r/slide" Target="slides/slide1.xml"/></Relationships>""")
        slide = ET.Element("{" + ns["p"] + "}sld")
        ET.SubElement(slide, "{" + ns["p"] + "}cSld").append(example_tree(join))
        dest.writestr("ppt/slides/slide4.xml", ET.tostring(slide))
        dest.writestr("ppt/slides/slide1.xml", f"""
            <p:sld xmlns:p="{ns['p']}" xmlns:r="{ns['r']}"><p:cSld><p:custDataLst>
            <p:tags r:id="t"/></p:custDataLst></p:cSld></p:sld>""")
        dest.writestr("ppt/slides/_rels/slide1.xml.rels", """
            <Relationships><Relationship Id="t" Type="r/tags" Target="../tags/tag1.xml"/></Relationships>""")
        dest.writestr("ppt/tags/tag1.xml", '<tags><tag name="BPMN_REFERENCE" val="YES"/></tags>')


class PowerPointTests(unittest.TestCase):
    def test_reference_and_slide_range(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "test.pptx"
            sample_file(file)
            for number in (0, 2, 3):
                result = checker.check(file, number)
                self.assertEqual(result.status, "FAIL")
                self.assertIn("Reference" if number == 2 else "1 to 2", result.errors[0])

    def test_ambiguous_id_and_unresolved_flow(self):
        tree = example_tree()
        tree[0][0][0].set("id", "2")
        tree[6][0][0].set("name", "BPMN:FLOW:broken")
        result = checker.Result()
        checker.parse(tree, result)
        self.assertEqual(codes(result), {"E001", "E004"})
        self.assertIn("duplicate shape ID #2", result.errors[-1])

    def test_group_and_ignored_objects(self):
        tree = example_tree()
        tree[3][0][0].set("name", "BPMN:TASK:a")
        extra = ET.SubElement(tree, "{" + checker.NS["p"] + "}sp")
        props = ET.SubElement(extra, "props")
        ET.SubElement(props, "{" + checker.NS["p"] + "}cNvPr", id="21", name="BPMN:WHEN:q")
        result = checker.Result()
        graph = checker.parse(tree, result)
        checker.check_structure(graph, result)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(len(graph.kinds), 6)
        self.assertEqual(len(graph.flows), 6)
        extra.tag = "{" + checker.NS["p"] + "}grpSp"
        extra.append(tree[2])
        tree.remove(tree[2])
        checker.parse(tree, result)
        self.assertIn("E001", codes(result))

    def test_broken_connector_ref(self):
        tree = example_tree()
        tree[6][0][0].set("name", "BPMN:FLOW:next")
        tree[6][0][1].remove(tree[6][0][1][1])
        result = checker.Result()
        checker.parse(tree, result)
        self.assertEqual(result.errors, ["E004  #7 next  Connector end is not attached to a shape."])

    def test_connector_attachment_messages(self):
        # Shape 13 is a caption. It exists but cannot be a process endpoint.
        cases = [
            ("", "2", "Connector start is not attached to a shape."),
            ("1", "", "Connector end is not attached to a shape."),
            ("", "", "Neither end of the connector is attached to a shape."),
            ("99", "2", "Connector start refers to missing shape #99."),
            ("1", "13", "Connector end is attached to #13, which the checker "
                        "cannot use as a process shape."),
            ("", "99", "Connector start is not attached to a shape. "
                       "Connector end refers to missing shape #99."),
        ]
        for begin, end, message in cases:
            with self.subTest(begin=begin, end=end):
                tree = example_tree()
                caption = ET.SubElement(tree, "{" + checker.NS["p"] + "}sp")
                props = ET.SubElement(caption, "props")
                ET.SubElement(props, "{" + checker.NS["p"] + "}cNvPr", id="13", name="Caption")
                tree[6][0][0].set("name", "BPMN:FLOW:next")
                ends = tree[6][0][1]
                for elem, key in zip(list(ends), (begin, end)):
                    if key:
                        elem.set("id", key)
                    else:
                        ends.remove(elem)
                result = checker.Result()
                graph = checker.parse(tree, result)
                self.assertEqual(result.errors, ["E004  #7 next  " + message])
                checker.check_structure(graph, result)
                report = result.report(DECK, 1)
                self.assertIn("Check E004 first", report)
                self.assertIn("6 process shapes, 5 connectors", report)
                self.assertIn("Search   SKIPPED", report)

    def test_invalid_gateway_only_counts_as_invalid(self):
        result = evaluate({"s": "START", "g": "XOR", "e": "END", "t": "TASK"},
                          ["sg", "gt", "tg", "ge"])
        self.assertIn("XOR: 0 splits, 0 joins, 1 invalid", result.summary)
        self.assertIn("XOR gateway connectors: 2 incoming, 2 outgoing.", result.errors[0])

    def test_input_messages(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing.pptx"
            self.assertIn("File not found", checker.check(path, 1).errors[0])
            path.write_bytes(b"invalid")
            self.assertIn("PowerPoint file structure", checker.check(path, 1).errors[0])
            with ZipFile(path, "w") as deck:
                deck.writestr("ppt/presentation.xml", "<presentation/>")
            self.assertIn("no slides", checker.check(path, 1).errors[0])

    def test_partial_search_does_not_change_fail_to_incomplete(self):
        result = evaluate({"s": "START", "j": "XOR", "x": "AND", "e": "END"},
                          ["sj", "jx", "xj", "xe"])
        report = result.report(DECK, 1)
        self.assertTrue(report.startswith("FAIL"))
        self.assertIn("Search   PARTIAL", report)
        self.assertIn("without limit", report)
        self.assertNotIn("INCOMPLETE", report)

    def test_duplicate_names_and_unnamed_connectors(self):
        tree = example_tree(join="AND")
        tree[3][0][0].set("name", "BPMN:TASK:a")
        result = checker.Result()
        graph = checker.parse(tree, result)
        checker.check_structure(graph, result)
        self.assertIn("AND join #5 j needs a token on #11 Arrow", result.errors[0])
        self.assertIn("#2 x [via #8 Arrow] > #3 a", result.errors[0])
        self.assertEqual({graph.node(n) for n in graph.kinds if graph.kinds[n] == "TASK"},
                         {"#3 a", "#4 a"})
        self.assertEqual(len(set(graph.flow_refs.values())), 6)

    def test_static_refs_and_repeated_routes(self):
        tree = example_tree()
        tree[8][0][1][1].set("id", "3")
        result = checker.Result()
        graph = checker.parse(tree, result)
        checker.check_structure(graph, result)
        self.assertIn("E006  #3 a", result.errors[0])
        self.assertIn("E008  No connector path from a Start event: #4 b", result.errors)
        self.assertIn("#2 x  These connectors all lead to #3 a: #8 Arrow, #9 Arrow", result.warnings[0])

    def test_concurrent_arrival_refs(self):
        tree = example_tree(join="XOR")
        tree[1][0][0].set("name", "BPMN:AND:split")
        result = checker.Result()
        checker.check_structure(checker.parse(tree, result), result)
        self.assertTrue(any("W101  #12 Arrow" in w for w in result.warnings))
        self.assertTrue(any("W102  #5 j" in w and "#10 Arrow, #11 Arrow" in w
                            for w in result.warnings))

    def test_native_slide_reorder_and_cli(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "Topology тест.pptm"
            for join, expected, code in (("OR", "PASS", 0), ("AND", "FAIL", 1), ("XOR", "WARN", 3)):
                sample_file(file, join)
                run = subprocess.run([sys.executable, str(ROOT / "check_bpmn.py"), str(file), "1"],
                                     capture_output=True)
                self.assertEqual(run.returncode, code, run.stderr)
                self.assertEqual(list(file.parent.iterdir()), [file])
                self.assertEqual(run.stderr, b"")
                report = run.stdout.decode("ascii", errors="replace")
                self.assertTrue(report.startswith(expected), report)
                self.assertIn("OR: 1 split", report)
                self.assertIn("peak 2 tokens", report)
                self.assertIn("COMPLETE", report)
                if code == 1:
                    self.assertIn("E101", report)


class SlideSelectionTests(unittest.TestCase):
    def run_cli(self, slides, file=DECK):
        output = StringIO()
        with redirect_stdout(output):
            code = checker.main([str(file), slides])
        return code, output.getvalue()

    def test_ranges_and_duplicates(self):
        self.assertEqual(checker.slide_ranges("1-5,66-88,3,13,18,20-25"),
                         [(1, 5), (13, 13), (18, 18), (20, 25), (66, 88)])
        self.assertEqual(checker.slide_ranges(" 8, 1-5, 6, 4 - 7, 8, 14 "), [(1, 8), (14, 14)])
        self.assertEqual(self.run_cli("4,4-4,4"), self.run_cli("4"))

    def test_reports_in_presentation_order(self):
        with patch.object(checker, "ZipFile", wraps=ZipFile) as opened:
            code, output = self.run_cli("10,8-9,3-5,4,8-10")
        opened.assert_called_once_with(DECK)
        self.assertEqual(code, 1)
        reports = output.split("\n" + "-" * 64 + "\n")
        self.assertEqual(reports[:-1], [checker.check(DECK, n).report(DECK, n)
                                        for n in (3, 4, 5, 8, 9, 10)])
        self.assertEqual(reports[-1], "Summary by slide\nFAIL   8\nWARN   9\nPASS   3-5,10\n")

    def test_mixed_exit_codes(self):
        self.assertEqual(self.run_cli("3-5")[0], 0)
        self.assertEqual(self.run_cli("3,9")[0], 3)
        with patch.object(checker, "LIMIT_STATES", 20):
            self.assertEqual(self.run_cli("3,9-10")[0], 4)
            self.assertEqual(self.run_cli("8-10")[0], 1)

    def test_bad_selection(self):
        for selection in ("", "0", "2-0", "3-2", "1,,4", "1-", "3-5-7", "3.5", "4,x", "2,"):
            with self.subTest(selection=selection), redirect_stderr(StringIO()) as message:
                with self.assertRaises(SystemExit) as exit_error:
                    self.run_cli(selection)
                self.assertEqual(exit_error.exception.code, 2)
                self.assertIn("argument slides", message.getvalue())

    def test_missing_slides_and_failed_slide(self):
        code, output = self.run_cli("1,3,11-1000000000")
        self.assertEqual(code, 1)
        self.assertIn("Reference slide", output)
        self.assertIn("PASS   bpmn-powerpoint.pptx   Slide 3", output)
        self.assertIn("E101", output)
        self.assertIn("Slides 12-1000000000", output)
        self.assertEqual(output.count("out of range"), 1)
        self.assertIn("FAIL   1,11-1000000000", output)

    def test_missing_file_reported_once(self):
        with TemporaryDirectory() as folder:
            code, output = self.run_cli("1,3-5", Path(folder) / "missing.pptx")
            self.assertEqual(code, 1)
            self.assertEqual(output.count("File not found"), 1)


class ExampleDeckTests(unittest.TestCase):
    def test_example_results(self):
        expected = ["PASS"] * 5 + ["FAIL", "WARN", "PASS", "FAIL"]
        for slide, status in enumerate(expected, 3):
            with self.subTest(slide=slide):
                result = checker.check(DECK, slide)
                self.assertEqual(result.status, status, result.errors)
                self.assertTrue(result.execution)
                self.assertFalse(result.incomplete)
                if status != "PASS":
                    self.assertIn("E101" if status == "FAIL" else "W104", codes(result))

    def test_visible_ids_match_example_diagnostics(self):
        deadlock = checker.check(DECK, 8).report(DECK, 8)
        self.assertIn("AND join #9 clearance needs a token on #17 on-call-ok", deadlock)
        self.assertIn("#5 log > #6 shift [via #14 day] > #7 manager", deadlock)
        self.assertIn("#16 manager-ok", deadlock)
        loop = checker.check(DECK, 9).report(DECK, 9)
        self.assertIn("#10 decision [via #23 failed] > #13 fix", loop)
        with patch.object(checker, "LIMIT_STEPS", 0):
            self.assertIn("#5 log", checker.check(DECK, 8).incomplete)

    def test_quick_start(self):
        run = subprocess.run(
            [sys.executable, "check_bpmn.py", DECK.name, "4"], cwd=ROOT,
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("PASS   bpmn-powerpoint.pptx   Slide 4", run.stdout)
        self.assertIn("Search   COMPLETE", run.stdout)


if __name__ == "__main__":
    unittest.main()
