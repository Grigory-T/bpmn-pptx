# bpmn-pptx

Check the control flow of one saved PowerPoint slide. The checker follows attached connectors, checks node degrees and explores token movements to find deadlocks, unreachable work and possible infinite loops. Results print directly in PowerShell.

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
Model   7 control nodes, 7 flows
Gateways (splits/joins)   XOR 1/1
Search   COMPLETE   8 states, 8 transitions, peak 1 token.
Completion   Possible from every state: yes. Every run finishes: yes.
Coverage   7/7 nodes fired, 7/7 flows used. At most one token per flow: yes.
Scope   One instance. Finish = zero live tokens. Conditions ignored.
```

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
python check_bpmn.py bpmn-powerpoint.pptx 10
python check_bpmn.py bpmn-powerpoint.pptx 11
```

## Check your own workflow

1. Save a copy of the deck. Duplicate a process slide, keeping one workflow per slide.
2. Use the Selection Pane (Alt+F10) to name ungrouped nodes, for example `BPMN:TASK:review`. Keep IDs unique. Use × for XOR and + for AND.
3. Snap both ends of every native connector to process nodes. Draw from source to target. Save the file.
4. Pass a relative or absolute file path and the slide number, counting from 1.

```powershell
python check_bpmn.py ".\My process.pptx" 3
```

**Check the printed node and flow counts first.** The reader identifies nodes by name and direction by connector attachments. It ignores ordinary text, visual styling and branch conditions. A misspelled type can leave a node outside the graph. A successful check covers only the extracted graph and the documented token rules.

## Results

| Verdict | Exit code | Meaning |
| --- | ---: | --- |
| PASS | 0 | Full search, all required properties hold, no warnings |
| FAIL | 1 | Invalid input or a proven violation |
| WARN | 3 | Full search, all required properties hold, review warnings |
| INCOMPLETE | 4 | Search stopped without a conclusive verdict |

Invalid command arguments return 2. Read the exit code with `$LASTEXITCODE`. Search coverage is separate. A partial search can already prove a failure.

## Specification and tests

- [Notation](docs/NOTATION.md) covers shapes, names, attachments and the origin of each rule.
- [Semantics](docs/SEMANTICS.md) defines transitions, firing rules and completion.
- [Properties](docs/PROPERTIES.md) lists error codes, warnings and exclusions.
- [Verification](docs/VERIFICATION.md) explains the search, limits and comparison results.

The search limits are constants at the top of [check_bpmn.py](check_bpmn.py). No configuration file is required. Run the tests from the repository root with the original example deck.

```powershell
python -B -m unittest -v test_bpmn
```
