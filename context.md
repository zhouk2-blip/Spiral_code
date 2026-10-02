# Research Campaign

This context describes an evidence-driven search campaign whose product is a reliably high-scoring algorithm. It distinguishes algorithm evolution, repeated evaluation, mechanism evidence, and human-guided research.

## Document contract

This file is the vocabulary companion to `graph_policy_improvement_plan.md`. Together, those two files are the complete design package: the implementation plan governs behavior, architecture, execution order, and acceptance; this file governs names and distinctions. Existing source code is implementation substrate. All historical planning files, research audits, diagrams, and chat history are superseded and are not required.

## Search graph

**Research Graph Protocol**:
The hard outer contract that governs graph provenance, comparable evaluation, evidence requirements, stage gates, resource boundaries, and human decision points without prescribing scientific directions.
_Avoid_: Graph Policy, Agent Search Policy

**Agent Search Policy**:
The evidence-conditioned, locally generated strategy by which the research agent chooses Anchors, hypotheses, experiment portfolios, and follow-up directions inside the Research Graph Protocol.
_Avoid_: Research Graph Protocol, fixed lane policy

**Algorithm Node**:
A single executable algorithm identified by one Code Hash and one Research Intent. Multiple seed evaluations belong to the same Algorithm Node.
_Avoid_: Run, replica node, score node

**Code Hash**:
An automatically computed identity for the effective algorithm source. It verifies that multiple Evaluation Replicas ran the same algorithm and is not a human-facing research identifier.
_Avoid_: Source fingerprint, score ID

**Evaluation Replica**:
One independent evaluation of an Algorithm Node under a specified seed. It adds evidence without changing the algorithm or creating a research child.
_Avoid_: Child, retry node, validation node

**Method Lineage**:
A single-parent family of Algorithm Nodes descending from one Discovery root. Discovery and Development preserve its method identity; Research in Depth preserves ancestry and investment while allowing evidence-driven method replacement.
_Avoid_: Branch score, candidate group

**Parent**:
The Algorithm Node whose complete implementation a Child inherits and against which the Child's one coherent mechanism is evaluated.
_Avoid_: Highest-score node, comparison-only baseline

**Child**:
An Algorithm Node that differs from its Parent by one coherent, pre-registered intervention. In Research in Depth that intervention may replace the complete method and establishes a joint effect.
_Avoid_: Replica, arbitrary descendant

**Anchor**:
The currently retained Parent from which a set of sibling experiments is created. An Anchor is selected for continued research, not defined as the highest single-seed score.

Research in Depth can temporarily explore two qualifying Anchors for at most two
rounds before retaining one. Each experimental Child still has one Parent.
_Avoid_: Champion, leader

**Sibling Wave**:
A bounded set of Children that share one Anchor and one open research scope before the next Anchor decision.
_Avoid_: Generation, chain

**Research Ticket**:
One planned research action, such as creating a Child, running an ablation, gathering missing replica evidence, or repairing a failed execution. A Research Ticket is scheduled onto an Execution Slot but is not itself a GPU or an Algorithm Node.
_Avoid_: Execution Slot, Algorithm Node, permanent lane

## Campaign progression

**Discovery**:
The stage that creates diverse Method Lineages, evaluates each root and one initial improvement, and selects lineages for deeper development.
_Avoid_: Random search, initialization only

**Development**:
The stage that decomposes each surviving method's end-to-end workflow into dependency-ordered functional Layers and improves one active Layer at a time under equal lineage budgets.
_Avoid_: Final tuning, unconstrained research

**Research in Depth**:
The human-entered stage that concentrates the campaign on one selected Method Lineage without a Layer Blueprint. Its active ticket portfolio scales with the available Execution Slots rather than a fixed ticket count.
_Avoid_: Finalization, consolidation

**Layer Blueprint**:
A versioned, method-specific workflow graph that names the method's functional Layers, their data and control flow, their interfaces, and their dependency-ordered Development sequence.
_Avoid_: Universal component template, question list, code-module list

**Layer**:
A functional stage or cross-cutting architectural concern in a method workflow. Its implementation may change while the interfaces and implementations of non-active Layers remain frozen for attribution.
_Avoid_: Graph depth, source file, campaign stage

**Survivor**:
A Method Lineage that passes a stage gate and receives budget in the next stage.
_Avoid_: Highest single-seed node

## Evidence

**Research Intent**:
A pre-edit causal claim linking an observed bottleneck, one mechanism, an implementation change, an activation observation, an expected score effect, and a falsifier.
_Avoid_: Score target, implementation description

**Mechanism Result**:
The conclusion about whether the intended mechanism was implemented and changed the predicted intermediate behavior.
_Avoid_: Activation verdict, final score result

**Anchor Eligibility**:
The conclusion about whether an Algorithm Node has complete, task-safe, and reliably non-inferior or improved score evidence to compete for Anchor selection.
_Avoid_: Promotion verdict, mechanism result

**Knowledge-only Finding**:
A mechanism whose activation was confirmed but whose reliable score evidence is insufficient for Anchor competition. It remains searchable evidence but is not automatically promoted.
_Avoid_: Failed implementation, winning node

**Curate Observation**:
An immutable record, keyed by the Algorithm Node's `node_id`, containing its intent, activation evidence, replica scores, Mechanism Result, Anchor Eligibility, applicability conditions, and failure causes. It has no separate observation ID in the initial implementation.
_Avoid_: Editable summary

**Mechanism Cluster**:
A stable, append-only grouping of related Curate Observations and their accumulated summary.
_Avoid_: Recomputed topic, node lineage

## Control and evaluation

**Execution Slot**:
A GPU-backed worker that can execute one Evaluation Replica at a time. The active slot count is derived from the GPUs assigned to the campaign, and a slot has no permanent Method Lineage or research-direction ownership.
_Avoid_: Research lineage, fixed ticket, permanent lane

**Eligible Shortlist**:
The policy-produced set of protocol-compliant, sufficiently evaluated Algorithm Nodes that an Anchor Selector may choose from.
_Avoid_: LLM-generated candidate set

**Anchor Selector**:
A constrained research judge that chooses an Anchor from an Eligible Shortlist and provides an auditable rationale.
_Avoid_: Graph policy, curator

**Research Brief**:
The persistent human objective or mechanism direction that opens Research in Depth for one selected Method Lineage.
_Avoid_: Round injection

**Round Injection**:
Advisory human context available for one round only. Its use or rejection is recorded, and it does not automatically claim a ticket or replace an Anchor.
_Avoid_: Persistent focus, command

**Search Seed**:
A seed visible to the campaign and reused consistently across comparable Algorithm Nodes.
_Avoid_: Confirmation seed

**Confirmation Seed**:
A seed withheld from the entire search and used only after a human selects the final algorithm.
_Avoid_: Additional search seed
