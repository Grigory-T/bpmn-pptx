# How tokens move

The model describes one process instance. Every step fires one enabled node. The rules allow every enabled firing order, including interleavings of parallel branches. Tasks finish atomically. There is no clock, scheduler priority or fairness assumption.

## Source of the execution rules

[OMG BPMN 2.0.2, §13.4, Tables 13.1–13.3](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=464) gives the token behavior of parallel, exclusive and inclusive gateways. The [project profile](NOTATION.md) separates each split from each join. The Python model also covers inclusive gateways beyond the deck's XOR and AND examples.

**Semantic abstraction.** The checker has no variable values or executable guards. It explores each individual XOR output and each nonempty OR output set, even when business data could rule out a choice. For example, a slide can require one true XOR condition while Python checks both routes as separate possibilities. A trace establishes possibility under this abstraction. It cannot establish which condition is true.

## Transition system

The **workflow graph** $G=(V,E)$ is a directed multigraph. Its vertices $V$ are control nodes and its edges $E$ are distinct sequence flows. The firing rules below define its **transition system**

$$
\mathcal{T}_G = (S, M_0, \rightarrow).
$$

- **State space** $S = \mathbb{N}_0^E$ contains all markings. A marking $M$ assigns each flow $e$ a nonnegative integer token count $M(e)$. A flow is marked when $M(e) > 0$.
- **Initial marking** $M_0$ has one token on the sole output of Start and zero elsewhere. Start fires exactly once, during initialization. It counts toward node coverage. The search counts states and transitions **after** Start.
- **Transition relation** $\rightarrow$ is a subset of $S \times S$. We write $M \rightarrow M'$ if and only if one enabled node can fire under the rules below and transform $M$ into $M'$.

## Labelled transitions

The **labelled transition system** records which action takes the process from one marking to the next.

$$
\mathcal{L}_G=(S,M_0,\Sigma,\Delta), \qquad
\Delta \subseteq S \times \Sigma \times S.
$$

The action set $\Sigma$ contains labels for firings after Start. A label is the node ID $v$ for an ordinary firing. For an XOR or OR split it is the pair $(v,P)$, where $P$ is the set of selected output flows.

For example, in the slide 8 trace `#5 log > #6 shift [via #14 day] > #7 manager`, gateway #6 chose flow #14. Native shape numbers identify objects for readers and do not affect the firing order. Either branch counts as a firing of `shift` for node coverage.

A triple $(M,a,M')$ belongs to $\Delta$, written $M \xrightarrow{a} M'$, exactly when an enabled firing with label $a$ takes $M$ to $M'$ under the rules below. Dropping the labels recovers the original transition relation.

$$
M \rightarrow M' \iff \exists a \in \Sigma \colon M \xrightarrow{a} M'.
$$

## Reachability graph

Let $R = \{M \in S \mid M_0 \rightarrow^{*} M\}$ be the set of markings reachable in zero or more steps. The **reachability graph** $R_G$ has these markings as vertices and retains every labelled transition between them.

$$
R_G = (R,\ \Delta \cap (R \times \Sigma \times R)).
$$

Two histories that reach the same marking have the same possible futures. Breadth-first search therefore expands each marking at most once. A **COMPLETE** search explores all of $R_G$. A **PARTIAL** search can establish that a task fired, but cannot establish that an unseen task never fires.

## Firing rules and completion

A move selects a set C of inputs to consume and a set P of outputs to produce. Every input in C needs a token. The new marking is

```
M'(e) = M(e) - 1[e in C] + 1[e in P]
```

The indicator is 1 if its condition holds and 0 otherwise. A firing removes one token per selected input. Extra tokens remain available.

| Node | Consume | Produce |
| --- | --- | --- |
| Task | One on its input | One on its output |
| End | One on its input | Nothing |
| XOR Split | One on its input | One on exactly one chosen output |
| XOR Join | One on any single marked input | One on its output per firing |
| AND Split | One on its input | One on every output |
| AND Join | One on every input, all required | One on its output |
| OR Split | One on its input | One on each output of any nonempty subset |
| OR Join | One on each currently marked input when ready | One on its output |

**Completion is the empty marking.** An End consumes one token. Other branches continue. A process with two parallel End events can finish after both tokens are consumed. The checker retains no count of past End firings. This is deliberate. With ordinary consuming Ends, atomic tasks and no other active work, zero tokens means the instance has finished. A single End firing never cancels other branches. Terminate events, running subprocesses and event subscriptions are outside this model. See [OMG BPMN 2.0.2, End Event](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=278).

## Inclusive join

For a join J let A be its marked inputs and B its empty inputs. For a set of inputs F, U(F) contains each flow from which a directed path reaches F without passing through J, including F itself. Let L be all currently marked flows in the process.

```
ready(J) = (A is nonempty) and (L intersect (U(B) minus U(A)) is empty)
```

For example, if one token waits at input A and a second token can reach only empty input B, the join waits. If that second token can reach either A or B, it does not block the join. The test uses graph paths. It does not evaluate branch conditions or predict which route a token will take. This implements the path rule in [OMG BPMN 2.0.2, Table 13.3](https://www.omg.org/spec/BPMN/2.0.2/PDF#page=466).

## What the abstraction means

Each split makes a fresh choice on every firing. The model assumes at least one valid choice. It cannot detect a real decision where all conditions are false and no default exists.

Suppose two splits depend on the same fixed number. The first takes a route requiring x > 10. The second can still choose a route labeled x <= 10 in the checker. This abstraction can introduce impossible deadlocks. It can also offer an exit that real data forbids. A witness describes a feasible token sequence under these rules. Business feasibility requires the missing data and conditions.

[Input contract](NOTATION.md) · [Properties](PROPERTIES.md) · [Algorithms](VERIFICATION.md)
