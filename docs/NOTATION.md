# Restricted BPMN 2.0.2 Control-Flow Profile

This is the project's name for a selection of BPMN elements with extra rules for drawing and checking one process in PowerPoint.

| Layer | What it defines |
| --- | --- |
| OMG BPMN 2.0.2 | The meaning of events, tasks, gateways and sequence flows. |
| Selected elements | The main `bpmn-powerpoint.pptx` uses ordinary Start and End events, tasks, sequence flows, XOR (×) and AND (+). The Python reader also accepts inclusive OR. Use only × and + in the deck. |
| Project conventions | One process per slide, explicit routing through separate splits and joins, and PowerPoint names and attachments that identify the graph. |

[OMG BPMN 2.0.2, §§2.2.1–2.2.2](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=32) defines full Process Modeling Conformance and three alternatives. Descriptive covers high-level models, Analytic adds detail, and Common Executable targets execution. Even Descriptive includes pools and message flows outside this reader. We claim none of these conformance levels.

## Which objects enter the graph?

The Python checker reads each selected slide independently from the **saved** presentation. A diagram is a directed multigraph. Each control shape is a vertex. Each attached connector between control shapes is an edge. Two connectors with the same endpoints are two distinct edges.

## Drawing contract

Use the Selection Pane (Alt+F10) to name each control shape. The second field gives its type. The third gives a short name for diagnostics.

| Example name | Meaning | Incoming | Outgoing |
| --- | --- | ---: | ---: |
| `BPMN:START:start` | Start, exactly one per slide | 0 | 1 |
| `BPMN:END:finish` | End, at least one per slide | 1 | 0 |
| `BPMN:TASK:review` | Atomic task | 1 | 1 |
| `BPMN:XOR:decision` | Exclusive gateway | 1 for split, 2+ for join | 2+ for split, 1 for join |
| `BPMN:OR:selection` | Inclusive gateway (Python only) | 1 for split, 2+ for join | 2+ for split, 1 for join |
| `BPMN:AND:parallel` | Parallel gateway | 1 for split, 2+ for join | 2+ for split, 1 for join |

Use one process per slide and keep control nodes ungrouped. Every node must lie on a directed walk from Start to some End. To combine a join with a split, draw two gateways and connect them. The checker infers direction from degree. It permits different gateway types at the two ends of a branch region and explores their behavior.

### Captions and conditions in the example deck

Give nodes and flows unique short names per slide. Start each short name with a lowercase letter and use lowercase letters, digits, hyphens or underscores. Use a thin circle for Start, a thick circle for End and a rounded rectangle for Task. Keep the gateway marker inside its diamond.

| Item | How to link it |
| --- | --- |
| Task title and optional description | Put them in the first and second paragraphs of the task shape. |
| Optional gateway caption | Name a separate text box `BPMN:LABEL:decision` for the gateway `BPMN:XOR:decision`. The shared short name links them regardless of distance. |
| Branch condition | Give each XOR split output one text box, for example `BPMN:WHEN:upper-route` for `BPMN:FLOW:upper-route`. Only one condition should hold per decision. |

These are drawing conventions. The Python checker ignores the caption and condition text. Optional data objects and associations on slide 1 are outside the control graph.

## Where the structural rules come from

The comparison concerns ordinary top-level processes. The links point to the applicable rules in OMG BPMN 2.0.2. The last column explains the project's choices.

| Element | BPMN 2.0.2 | Project rule and reason |
| --- | --- | --- |
| Start | [Several starts](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=268) are possible. A start has [no inputs and can have several outputs](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=274). | Exactly one Start with one output gives one initial token on a known flow. Use an AND split to launch parallel work. |
| End | [Several ends and several inputs per end](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=278) are allowed. Ends have no outputs. | At least one End, each with one input. Separate Ends let branches finish independently. Use a join before a shared End to make the merge behavior explicit. |
| Task | [An activity can have several inputs or outputs](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=181). | Exactly one of each keeps routing decisions and synchronization visible in gateways. |
| Gateway | [A gateway must split or merge](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=319). One input and one output violate this rule. Mixed gateways are allowed. | Give each gateway one role so its degree identifies the operation. Remove a pass-through gateway. Replace a mixed gateway with a join followed by a split. Both cases trigger E011. |
| Cycles | [Control flow may contain cycles](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=475). | Retries are allowed. Every node must have a path to an End. The [behavioral checks](PROPERTIES.md) distinguish a repeatable retry with an exit from a state that cannot finish. |

## Optional modeling guidance

[Seven Process Modeling Guidelines (7PMG)](https://www.vdaalst.com/publications/p574.pdf#page=11) recommends keeping diagrams and branching simple, using structured branches, naming tasks with a verb and object, and decomposing models above 50 elements. It also favors one start and one end and discourages OR. We require one Start, allow separate Ends and keep OR available in Python. The checker imposes no 50-element cutoff, naming style or requirement to pair every split with a matching join.

[SAP Signavio rules 4.25–4.28](https://help.sap.com/docs/signavio-process-manager/workspace-admin-guide/modeling-convention-rules-for-bpmn-2-0) illustrate similar conventions for multiple flows, separate splits and joins, and one start. These examples explain the design choices. The [property catalog](PROPERTIES.md) lists the rules that affect a verdict.

## Native IDs and diagnostic labels

In `BPMN:XOR:shift`, `shift` is the author's short name. PowerPoint separately assigns a numeric ID to each shape, including each connector. The checker reads this number from the saved shape’s `p:cNvPr/@id`. The [VBA module](../ShapeIDs.bas) reads the same number from `Shape.Id`. The slide number and native ID together locate the object. The position in the Shapes collection can change with stacking order.

`ShowShapeIDs` places red labels on top-level control nodes, attached flows between them, explicitly named flows and groups containing control nodes. An invalid group gets the group ID reported by E001. The macro also labels the control symbols on the notation slide. Its tagged overlays have ordinary names and no connections, so they stay outside the graph. `ClearShapeIDs` removes the tagged overlays.

IDs can change when copying or replacing shapes. Refresh labels and check the same saved revision. A missing native ID appears as `#?` when unavailable. Missing objects and file-level errors have no label.

## What the reader actually uses

- Slide numbers start at 1 and follow saved presentation order, including hidden slides. The reader resolves the slide relationship from `ppt/presentation.xml`. Slides tagged `BPMN_REFERENCE=YES` are reference material.
- A top-level PowerPoint shape (`p:sp`) enters the graph if its name begins with the recognized BPMN prefix and type, matched case-insensitively. Use the exact spelling in the table. The reader tolerates a missing short name and substitutes the native ID.
- Attachments resolve by native PowerPoint shape ID. Copied names remain distinct. Every node and flow reference includes the native ID, even when its short name is unique.
- A native connector (`p:cxnSp`) goes from the begin attachment to the end attachment. A decorative arrowhead reversal leaves these attachments in place. Draw the connector from source to target. Give it a name such as `BPMN:FLOW:approve` to make a trace easier to read.
- All native connectors whose endpoints are recognized nodes count, regardless of name. The console calls the begin attachment the **connector start** and the end attachment the **connector end**. An explicitly named `BPMN:FLOW:` connector raises E004 if either endpoint lacks a unique process shape. Other connectors outside the control graph are ignored.
- Geometry, markers, color, size, captions, descriptions, conditions and data objects carry no control semantics here. A diamond named `BPMN:AND:join` is an AND gateway even if the visible text says X.

**Check the printed process shape and connector counts.** A misspelled type or unnamed component can fall outside the extracted graph. A passing result applies to the extracted graph. Native top-level PowerPoint objects and valid saved OOXML are assumed. The checker does not interpret pictures, SmartArt, embedded diagrams or BPMN XML.

[Execution rules](SEMANTICS.md) · [Property catalog](PROPERTIES.md) · [Verification evidence](VERIFICATION.md)
