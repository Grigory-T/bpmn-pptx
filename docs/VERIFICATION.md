# How to read and reproduce a result

Run from the repository root in PowerShell. Save the presentation first.

```powershell
python check_bpmn.py bpmn-powerpoint.pptx 3-5,8,10-11
python -B -m unittest -v test_bpmn
```

The first command checks slides 3, 4, 5, 8, 10 and 11. Each slide has its own graph, search limits and console report. The second checks the example deck and runs regression tests with synthetic graphs and temporary OOXML files. Both use the Python standard library.

## What the evidence supports

The tests exercise this [project profile](NOTATION.md) and its [token model](SEMANTICS.md). For example, slide 8 of the main `.pptx` uses an XOR split and an AND join with valid degrees but sends one token to a join that needs two. E101 concerns reachable behavior. E011 instead concerns gateway degree and can be checked before search. Neither the example results nor the independent comparisons establish OMG conformance.

## Three separate questions

1. **Property coverage.** [PROPERTIES.md](PROPERTIES.md) lists the checks and advisories. A verdict covers that list.
2. **State coverage.** COMPLETE means every reachable marking and every enabled move under [SEMANTICS.md](SEMANTICS.md) was explored. PARTIAL means exploration stopped early. SKIPPED means the input or structure prevented execution.
3. **Semantic scope.** The checker represents the [extracted control graph](NOTATION.md). Input omissions, actual branch predicates, business timing and other process instances fall outside that model. Full state coverage applies only inside it.

## Algorithm

1. Resolve the selected slide through the presentation relationships. Index native shape IDs and connector attachments. Check degrees and traverse the graph forward from Start and backward from all Ends.
2. Skip execution on an input, endpoint, boundary-count or degree error. E008 and E009 still allow token search when the graph has well-defined firing rules.
3. Explore breadth first from the marking immediately after Start. Store a marking as a sorted tuple of flow IDs with multiplicity. Try each enabled firing, including all XOR alternatives, all nonempty OR subsets and every interleaving. With k OR outputs there are 2^k - 1 choices. Identical markings share future behavior, so expand each only once.
4. Record successor arcs, predecessors, node and flow coverage, token multiplicities and nonempty states with no moves. Parent links give a shortest route to the first deadlock. For the first deadlock the report shows up to three blocked joins and their missing inputs. In the console, each node is a process shape and each flow is a connector. The steps show slide-local IDs, with the selected connectors in brackets after each XOR or OR split. E102 gives an example of occupied flows in a state that cannot finish.
5. After full enumeration, traverse predecessors from the empty marking. The resulting set F consists exactly of states that can finish. Search both F and its complement for directed cycles. Every cycle lies wholly on one side because all states on a cycle reach each other. An infinite run in this finite graph must repeat a state. A repeated state also permits indefinite replay.
6. Report option to finish, termination of every maximal run, node and edge coverage, and flow safeness only after full exploration. A safe process may still deadlock. A completing process may still permit an infinite retry loop.

### Configuration and limits

The three constants below are defined near the top of [check_bpmn.py](../check_bpmn.py). They bound search effort. They do not impose a one-token capacity on any flow. Raising them can increase runtime and memory use.

| Limit | Default | Meaning |
| --- | ---: | --- |
| `LIMIT_STATES` | 10,000 | Distinct stored markings, including the initial marking |
| `LIMIT_STEPS` | 50,000 | Generated firing choices across the search |
| `LIMIT_TOKENS` | 64 | Live tokens across all flows in one marking |

The checker stops when another expansion would exceed a limit. A partial search reports observed counts. A generated successor can contribute to the transition count and peak even when it cannot be stored. The checker withholds whole-graph conclusions. A cap alone proves neither unboundedness nor failure.

**Growth certificate.** For models without inclusive joins, extra tokens cannot disable a chosen firing. When a step increases the token total, the checker compares its successor with up to 128 markings on the parent chain. If the successor contains every token of an ancestor plus at least one extra, replaying the intervening moves can add those extra tokens repeatedly. E105 records this proof and stops enumeration. Limiting the ancestor search can miss witnesses. An inclusive join can become disabled by an added token, so the checker disables this proof whenever such a join is present. The ordinary search limits still apply.

### Status and precedence

| Priority | Result | Exit | Rule |
| ---: | --- | ---: | --- |
| 1 | FAIL | 1 | Input error or any proven mandatory violation, even during partial exploration |
| 2 | INCOMPLETE | 4 | Search stopped before exhaustive enumeration without a proven error |
| 3 | WARN | 3 | Complete search with advisory findings only |
| 4 | PASS | 0 | Complete search with no findings |

The checker merges overlapping and adjacent selections before reading slides in presentation order. It continues after a slide error and reports missing slide ranges together. A file-level error appears once. When multiple slide numbers are requested, the summary groups them by verdict. The exit code follows the highest-priority verdict in the table.

Invalid command-line arguments, including zero, reversed ranges and empty list entries, exit with 2 before any slides are checked. The console shows the first ten findings per severity, up to six names per abbreviated list and up to seven steps of a long path or cycle. Counts cover the whole explored portion.

## Verification evidence

The suite covers the quick start, native ID references and the expected outcomes of the nine process slides. It covers all nine two-branch split/join combinations, all seven choices at a three-way OR Split, the nonlocal inclusive join rule, multiplicities, cycles, growth, search limits, counterexamples, parsing and PowerShell-compatible console behavior. Examples are indexed in [PROPERTIES.md](PROPERTIES.md).

### Petri-net comparison

A separate comparison used PM4Py 2.7.23.16 on the nine example workflows and six small graphs. The checker and test suite run without PM4Py. Each flow became one Petri-net place. Start consumed the single source token. Tasks and AND gateways used one transition each. XOR alternatives used separate transitions. Each End deposited a token into a shared output place.

The comparison removed the pre-Start marking, projected away the output place and compared the **sets of active markings and node-labeled firing arcs**, including both endpoints. All 15 matched. WOFLAN separately evaluated the full net with a single required output token.

| Example | Active markings | Firing arcs | Python | WOFLAN sound |
| --- | ---: | ---: | --- | --- |
| Slide 3 | 5 | 4 | PASS | Yes |
| Slide 4 | 8 | 8 | PASS | Yes |
| Slide 5 | 8 | 8 | PASS | Yes |
| Slide 6 | 8 | 8 | PASS | Yes |
| Slide 7 | 16 | 20 | PASS | No |
| Slide 8 | 6 | 5 | FAIL | No |
| Slide 9 | 12 | 13 | WARN | Yes |
| Slide 10 | 707 | 2,307 | PASS | Yes |
| Slide 11 | 617 | 1,929 | FAIL | No |
| XOR Split, XOR Join | 7 | 7 | PASS | Yes |
| XOR Split, AND Join | 5 | 4 | FAIL | No |
| AND Split, XOR Join | 16 | 23 | WARN | No |
| AND Split, AND Join | 7 | 7 | PASS | Yes |
| Retry loop with exit | 6 | 6 | WARN | Yes |
| Parallel Ends | 5 | 5 | PASS | No |

Three cases illustrate why the verdicts differ. The XOR Join may pass two arrivals onward, the retry loop may repeat indefinitely, and parallel Ends can produce two final tokens. See the [classical soundness comparison](PROPERTIES.md#relationship-to-classical-workflow-soundness).

The audit shares the PowerPoint reader with the checker and tests the execution engine independently. This Petri-net comparison excludes inclusive gateways. The separate path audit below tests their firing rules.

### Inclusive gateway audit

A separate reference calculation followed [BPMN 2.0.2, Table 13.3](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=466). The figures below describe that comparison. The bundled tests cover selected gateway cases.

The checker walks backward from the join inputs. The reference calculation starts at each live flow, enumerates simple forward paths and stops at the first visit to the join. Removing a repeated vertex from a path preserves reachability, so this method also covers cyclic fragments. For each live flow that can reach an empty input, the reference looks for a path from that same flow to a marked input. It computes the expected successor by subtracting one token per marked input and adding one output token. The comparison checks both firing permission and the entire resulting marking.

| Cases tested | Result |
| --- | --- |
| OR Split with 2 through 8 outputs and two input tokens | All 501 nonempty output choices matched an independent bit-mask enumeration. Each firing left one input token. |
| OR Join with two or three inputs, including feedback paths | All 104,976 graph and marking pairs matched. The join could fire in 91,616 cases and waited in 13,360. |

The join family has vertices s, a, b, c and J. The fixed edges are J to c, s to c, a to J and b to J. Each of the six directed edges between distinct members of {a,b,c} and the edge c to J may be present independently. That gives 128 fragments. Each join input carries 0, 1 or 2 tokens. Every other edge carries 0 or 1. Some fragments violate whole-process degree rules and some markings may be unreachable. They test the individual operator, including waiting and leftover tokens. This audit does not establish correctness for every process, the PowerPoint parser or the whole state search.

### Why a token limit and a growth proof differ

A proof requires a reachable firing sequence from M to M + D, where D has no negative component and is positive on at least one flow. Without inclusive joins, each enabled move remains enabled with extra tokens. Induction over that same sequence gives M + kD after k repetitions for every positive integer k. This proves unboundedness in the abstract model.

An OR Split can choose a direct path to an OR Join and optionally a longer path through a task. The direct token alone enables the join. Adding a token before the task disables it until the other input arrives. Both markings are reachable. This counterexample explains the conservative proof guard.

| Regression test | Evidence |
| --- | --- |
| `test_growth_requires_strict_multiset_cover` | A larger total with a missing token on another flow fails the certificate. |
| `test_growth_lookback_boundary` | Two loops can each leave another token waiting at End on every lap. With a three-token limit, the 128-step loop yields E105. The 129-step loop exceeds the lookback and returns INCOMPLETE. |
| `test_bounded_fork_above_token_limit` | A bounded three-way AND fork returns INCOMPLETE at a two-token cap and PASS at normal limits. |
| `test_inclusive_join_can_be_disabled_by_an_added_token` | The reachable pair above demonstrates why a growth proof cannot assume monotonicity with OR joins. |

The proof justifies the growth criterion under its assumptions. The tests check selected implementations and examples. A machine-checked proof of the verifier as a whole remains open.
