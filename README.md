# bpmn-pptx

Check the control flow on one or more slides in a saved PowerPoint presentation. The checker follows attached connectors, counts incoming and outgoing connectors per shape and explores token movements to find deadlocks, unreachable work and possible infinite loops. Results print directly in PowerShell.

## Quick start

Install Git and Python 3.10 or newer. The checker uses the standard library. It reads the presentation directly, so checking requires no PowerPoint installation, macros, virtual environment or packages.

```powershell
git clone https://github.com/Grigory-T/bpmn-pptx.git
cd bpmn-pptx
python check_bpmn.py bpmn-powerpoint.pptx 4
```

If your Python launcher is `py`, use `py -3` in place of `python`. With uv you can also run `uv run --no-project --python 3.12 check_bpmn.py bpmn-powerpoint.pptx 4`.

```text
PASS   bpmn-powerpoint.pptx   Slide 4
Diagram   7 process shapes, 7 connectors
Gateways   XOR: 1 split, 1 join
Search   COMPLETE   8 states, 8 transitions, peak 1 token.
Completion   Can finish from every state: yes. Every run finishes: yes.
Coverage   7/7 process shapes executed, 7/7 connectors used.
Tokens   At most one token per connector at a time: yes.
Scope   One process instance. Branch conditions ignored. The process finishes when no tokens remain.
```

## Select slides

Use a single number, a range or a comma-separated list. Ranges include both ends. Numbers start at 1 and follow the saved PowerPoint order, including hidden slides.

```powershell
python check_bpmn.py bpmn-powerpoint.pptx 3-7
python check_bpmn.py bpmn-powerpoint.pptx 10,8-9,3-5,4,8-10
```

The second command checks slides 3, 4, 5, 8, 9 and 10 once each. A line separates the reports. The final summary groups slide numbers by verdict.

```text
Summary by slide
FAIL   8
WARN   9
PASS   3-5,10
```

Keep the selection together as one argument. If you include spaces, quote it like `"3-5, 8, 10"`. A failed slide or a number beyond the end of the file does not stop the remaining checks. FAIL takes priority over INCOMPLETE, then WARN, then PASS.

## Examples

Open [the editable presentation](bpmn-powerpoint.pptx). Slides 1 and 2 explain the notation and gateway rules. The remaining slides are runnable models.

| Slide | Workflow | Expected result |
| ---: | --- | --- |
| 3 | Service desk intake | PASS |
| 4 | Expense claim review | PASS |
| 5 | Employee onboarding | PASS |
| 6 | Invoice routing | PASS |
| 7 | Product returns with two independent ends | PASS |
| 8 | Repair approval with a missing second approval | FAIL |
| 9 | Software release with a retry loop | WARN |
| 10 | Warehouse opening with an XOR join | PASS |
| 11 | Same warehouse with an AND join | FAIL |

Compare the last two slides. The shipping team selects one route. An XOR join accepts either arrival. An AND join blocks because it needs both.

```powershell
python check_bpmn.py bpmn-powerpoint.pptx 10-11
```

## Check your own workflow

1. Save a copy of the deck. Duplicate a process slide, keeping one workflow per slide.
2. Use the Selection Pane (Alt+F10) to name ungrouped process shapes, for example `BPMN:TASK:review`. Keep short names unique. Use × for XOR and + for AND.
3. Snap the start of each connector to the shape it leaves and the end to the shape it enters. Save the file.
4. Pass a relative or absolute file path and your slide selection.

```powershell
python check_bpmn.py ".\My process.pptx" 3
```

**Check the printed process shape and connector counts first.** The reader identifies process shapes by name and direction by connector attachments. It ignores ordinary text, visual styling and branch conditions. A misspelled type can exclude a process shape from the check. A successful check covers only the extracted graph and the documented token rules.

## Match diagnostics to the diagram

The report header identifies the slide. Each `#number` is PowerPoint's native **Shape.Id** on that slide. For example, run `python check_bpmn.py bpmn-powerpoint.pptx 8`.

```text
E101  Deadlock in 2 states. Tokens remain but no process shape can execute.
      First deadlock: AND join #9 clearance needs a token on #17 on-call-ok.
      Steps: #5 log > #6 shift [via #14 day] > #7 manager
```

Look for gateway **#9** and connector **#17** on slide 8. The path shows gateway **#6** choosing connector **#14**. A missing element, such as an absent Start, has no shape ID.

### Reading connector errors

For example, a diagram with a detached connector might produce this message.

```text
E004  #13 task-decision  Connector start is not attached to a shape.
```

In PowerPoint, select connector **#13**. Drag its start onto a connection point on the shape it leaves. The end attaches to the shape it enters. Save and rerun the checker. A connector that looks connected may only touch the outline. The checker excludes broken connectors from the graph. Fix E004 first because the missing connection can cause other count and path errors.

### Optional red labels in PowerPoint

1. Create a blank macro-enabled presentation (`.pptm`) to hold the module. Keep the diagram in its own `.pptx`.
2. Press **Alt+F11**, select the blank presentation's VBA project and choose **File > Import File**. Select [ShapeIDs.bas](ShapeIDs.bas). Save the `.pptm` and keep it open.
3. Activate the diagram window. Press **Alt+F8**, select **All open presentations** if needed, and run **ShowShapeIDs**. This refreshes the red numbers on every slide of the active presentation.
4. Save the diagram before checking it. After moving, copying or replacing shapes, rerun **ShowShapeIDs**. Use **ClearShapeIDs** to remove only the generated labels.

The macro labels process shapes and connectors, including disconnected `BPMN:FLOW:` connectors and groups that contain process shapes. It skips titles, conditions and captions. Labels are separate shapes. You can move one by hand on a crowded diagram. The Python checker works with or without them.

## Results

A **process shape** is a Start event, End event, task or gateway. The formal specification calls it a node. A **connector** between process shapes represents a BPMN sequence flow. Each **token** marks an active branch. A **state** records the token count on every connector. One **transition** executes a process shape. A **run** follows a sequence of transitions from Start until the process finishes, blocks or continues forever. **Peak** is the largest total token count seen during the search.

**Can finish from every state** asks whether at least one path to completion remains in each reachable state. **Every run finishes** asks whether all paths finish. Slide 9 can always finish but can also retry forever. **Coverage** counts the shapes that execute and the connectors that carry a token in at least one run.

| Verdict | Exit code | Meaning |
| --- | ---: | --- |
| PASS | 0 | Full search, all required properties hold, no warnings |
| FAIL | 1 | Invalid input or a proven violation |
| WARN | 3 | Full search, all required properties hold, review warnings |
| INCOMPLETE | 4 | Search stopped without a conclusive verdict |

Invalid command arguments return 2. Read the exit code with `$LASTEXITCODE`. Search coverage is separate. `COMPLETE` means the checker explored all reachable states and transitions. `PARTIAL` means it stopped early. `SKIPPED` means an input or diagram error prevented the search. A partial search can already prove a failure.

## Specification and tests

- [Notation](docs/NOTATION.md) covers shapes, names, attachments and the origin of each rule.
- [Semantics](docs/SEMANTICS.md) defines transitions, firing rules and completion.
- [Properties](docs/PROPERTIES.md) lists error codes, warnings and exclusions.
- [Verification](docs/VERIFICATION.md) explains the search, limits and comparison results.

The search limits are constants at the top of [check_bpmn.py](check_bpmn.py). No configuration file is required. Run the tests from the repository root with the original example deck.

```powershell
python -B -m unittest -v test_bpmn
```
