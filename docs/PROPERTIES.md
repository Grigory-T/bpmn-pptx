# What the verdict covers

**PASS** means the extracted control graph passed all mandatory checks, the full reachable state graph was explored and no advisory pattern was found. Under the [token rules](SEMANTICS.md), every maximal run then reaches zero active tokens. A maximal run either continues forever or stops when no move is enabled.

**WARN** means all mandatory checks passed and the complete search found a pattern worth reviewing. An optional retry loop, for example, permits infinite repetition even though completion remains possible.

**FAIL** means an input problem or a proven violation. **INCOMPLETE** means a limit prevented a verdict and no error has been established. See [verification](VERIFICATION.md) for precedence and exit codes.

## How to interpret a rule

| Source or purpose | Example | Effect on a result |
| --- | --- | --- |
| BPMN requirement | A gateway must split or merge. | E011 rejects a gateway with one input and one output. |
| Project constraint | A gateway has only one role. | E011 also rejects a mixed gateway. A model allowed by BPMN can fail this profile. |
| Modeling guidance | Prefer structured branches and short action names. | No verdict depends on this advice. |
| Behavioral property | A reachable marking with tokens must permit a move. | E101 proves a deadlock in the token model. |
| Semantic abstraction | Each XOR output is possible independently of the data. | Defines the runs being checked. Condition truth receives no verdict. |

See [structural sources](NOTATION.md#where-the-structural-rules-come-from) and [execution assumptions](SEMANTICS.md#source-of-the-execution-rules). PASS applies to the extracted graph under those assumptions. It does not certify OMG conformance or the business rules.

## Property catalog

G is the extracted graph. R is the set of markings reachable from the initial marking. A path may have length zero. The test names below refer to `test_bpmn.py`, with the leading `test_` omitted.

### Input and static requirements

| Code | Required property and algorithm | Boundary or counterexample test |
| --- | --- | --- |
| Input error | Resolve a readable, in-range process slide in presentation order. Reject tagged references. | `reference_and_slide_range`, `native_slide_reorder_and_cli` |
| E001 | Each control node must be an ungrouped native shape. Control nodes and sequence flows need unambiguous native IDs. Inspect the shape tree and count IDs. | `ambiguous_id_and_unresolved_flow`, `group_and_ignored_objects` |
| E004 | Resolve both ends of each declared FLOW to control nodes by ID. The message identifies the connector start, end or both. It distinguishes a detached endpoint from a reference to a missing, duplicate or unsupported shape. | `ambiguous_id_and_unresolved_flow` |
| E002, E003 | Count exactly one Start and at least one End. | `missing_boundaries`, `parallel_ends` |
| E006, E007 | Count incoming and outgoing edges separately. Require Start (0,1), Task (1,1) and End (1,0). | `invalid_gateway_and_task_degrees` |
| E011 | Each XOR, AND or OR gateway has degree (1,k) or (k,1), k >= 2. | `invalid_gateway_and_task_degrees` |
| E008 | Every node is reachable by directed edges from Start. Traverse G forward when a start exists. | `disconnected_cycle` |
| E009 | Every node has a directed path to some End. Traverse G backward from all ends when present. | `loop_without_exit` |

These checks apply to objects selected by the [reader contract](NOTATION.md). They cover a subset of notation syntax. A directed path alone cannot establish that a node can actually fire.

### Execution requirements

| Code | Required property and algorithm | Boundary or counterexample test |
| --- | --- | --- |
| E101 | Every nonempty reachable marking has at least one enabled move. Check outgoing transitions of each fully expanded state. One observed deadlock suffices. | `gateway_combinations` with XOR Split and AND Join |
| E102 | **Option to complete.** Every M in R has a path to the empty marking. Traverse the state graph backward from empty and report the complement. | `trapped_branch_with_successful_alternative` |
| E103 | No reachable cycle inside the E102 complement. A depth-first back edge there witnesses infinite repetition without a path to completion. | `loop_without_exit` |
| E104 | For every control node there exists a run that fires it. Compare the fired set, including Start, with all nodes. | `disconnected_cycle`, `trapped_branch_with_successful_alternative` |
| E106 | For every edge there exists a reachable marking with a token on it. Collect the initial edge and every produced edge. | `disconnected_cycle` |
| E105 | The total live token count must be bounded. A strict repeatable increase proves a violation. A complete finite search proves a bound. Other partial searches leave boundedness open. | `unbounded_growth`, `or_join_growth_guard`, `limits_cannot_pass` |

E102, E103, E104 and E106 require complete exploration. E101 and E105 can establish a failure early. A reachable deadlock also violates E102. A closed loop can violate E102 without a deadlock.

### Advisory properties and derived conclusions

| Code or output | Exact observation and interpretation | Test |
| --- | --- | --- |
| W002 | Two outputs of a split target the same node. Compare the target set with the number of outputs. This suggests redundant routes. Their business purpose is unknown. | `redundant_routes` |
| W101 | Some reachable M has M(e) > 1 on a flow e. Count tokens per flow. This violates flow **1-safeness**. It may be intentional. | `completion_and_safeness_are_independent` |
| W102 | At least two tokens are simultaneously on inputs of one XOR Join, including multiple tokens on one input. Each passes independently. Repeated downstream work is possible. | `gateway_combinations` with AND Split and XOR Join |
| W104 | The states that can reach empty contain a cycle. A depth-first back edge witnesses an infinite choice sequence with an available exit. | `loop_with_exit` |
| Every run finishes | For a complete finite search, every maximal run reaches empty exactly when there is no nonempty deadlock and no reachable cycle. No fairness assumption forces an exit. | `loop_with_exit`, `parallel_ends`, `loop_without_exit` |
| Peak and safeness | Peak counts **all** active tokens. Safeness checks each edge separately. Two parallel branches can have peak 2 and still be safe. A partial peak is only an observed lower bound. | `parallel_ends`, `completion_and_safeness_are_independent` |

A warning is a precise observation. Its interpretation as a design problem depends on intent. A task may run twice without overlapping tokens. The checker does not track full task histories.

## Relationship to classical workflow soundness

Classical soundness uses a workflow net with a designated output place o. The distinctions below follow [van der Aalst et al., Definition 5.1](https://www.vdaalst.com/publications/p628.pdf#page=11).

| Classical requirement | What this checker establishes |
| --- | --- |
| Option to complete | E102 uses zero live tokens as the goal. Classical soundness requires reaching exactly one token in o and none elsewhere. |
| Proper completion | The checker discards each End token. It cannot observe an early arrival at o or a second arrival there. No classical proper-completion verdict is issued. |
| No dead transitions | E104 and E106 cover control nodes and flows. A Petri-net translation may have multiple transitions per node. Coverage does not assert that every combination of OR outputs or join inputs occurred. |

For a concrete difference, draw Start, an AND Split and two separate Ends. Both tokens can be consumed and every run finishes. The checker returns PASS. If both Ends feed a shared final place, one token arrives while work remains, then a second token arrives. This violates classical proper completion. Conversely, a sound retry loop can receive W104. A separate [comparison](VERIFICATION.md) reproduces both cases.

## What additional evidence would change the scope?

| Deliberate exclusion | Missing information |
| --- | --- |
| Full BPMN syntax, labels and visual consistency | A complete notation schema and drawing rules. The reader extracts only control topology. |
| Real condition feasibility and data flow | Executable guards, variable domains, updates and initial values. Contradictory choices can appear in the abstract graph. |
| Data races and resource contention | Read/write sets, timing, resource ownership and capacities. W102 concerns tokens only. |
| Deadlines, service times and timeouts | Clocks, durations and timer semantics. |
| Costs and optimality | An objective function, workload and branch probabilities. W002 identifies one local pattern. |
| Compliance and custom invariants | Formal policies, observable events and predicates to evaluate. |
| Conformance to real work | Actual event logs with case IDs and a mapping to model actions. |
| Interacting instances and messages | Instance correlation, message delivery and shared-state rules. Each run models one instance. |
