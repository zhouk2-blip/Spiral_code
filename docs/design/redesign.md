# Agent-Directed Research Graph Protocol

Status: authoritative implementation specification for a new campaign

Date: 2026-09-03

Scope: implement the campaign protocol, research graph, evidence model, agent contracts, scheduling, and stage machinery specified here. This document authorizes the corresponding changes to the existing implementation and supplies the acceptance criteria for completion.

Deployment assumption: this specification applies to a new campaign. Existing campaign artifacts remain untouched and are not imported; backward compatibility and data migration are out of scope.

Amended 2026-11-12 (stage flow). Three decisions replace what Sections 1, 6-9, 12, 13 and 17 originally said, and those sections now state them:

1. **Development is merged into Discovery.** No Blueprint or Layer stands before the human gate. After the screen, each finalist receives a configured, finite budget of free improvement inside Discovery (Section 6.5), and a human then selects the lineage that enters Research in Depth.
2. **Finetune is a new stage after Research in Depth** (Section 9A). A human stops deep research and selects one Algorithm Node. A Blueprint decomposes that node and plans its refinement; `improve` refines it Layer by Layer along that node's branch, creating new Children and leaving every earlier record as it is. Hidden confirmation follows Finetune.
3. **The Anchor Selector is merged into the Search Policy** (Section 12). One role holds both decisions as separate requests: ordinarily it arranges each experiment's Parent and change; at a prescribed boundary it selects the Anchor from the frozen Eligible Shortlist. The distinction between Parent and Anchor and every evaluation constraint behind the shortlist are unchanged.

Section 7 is retained as the specification of the Sibling-Wave and Layer mechanics. It no longer describes a stage: read "Development" there as Finetune, applied to the one selected node rather than to four survivors.

## 0. Specification contract

The complete design input consists of exactly two files:

1. `graph_policy_improvement_plan.md` — authoritative behavior, architecture, implementation order, verification, and acceptance criteria;
2. `CONTEXT.md` — authoritative vocabulary for the same design.

Existing repository source and tests are the implementation substrate, not an additional source of product requirements. All historical planning documents, local research audits, diagrams, and chat history are superseded and are not required to interpret or implement this specification. External links are not required at implementation time.

When the existing implementation conflicts with this specification, preserve unrelated behavior but replace the conflicting campaign behavior. When wording appears ambiguous, first resolve it from the invariants, state machine, schemas, configuration surface, and acceptance criteria in this file; do not recover a decision from historical documents.

Implementation proceeds through the milestones in Section 18. Each milestone ends only when its stated completion criterion and relevant tests pass. Production campaign bootstrap must fail with a precise validation error when a required launch setting is absent; implementation and fixture tests may proceed with explicit test values.

## 1. Executive decision

The campaign exists to produce a reliably high-scoring algorithm. Mechanism knowledge is not a second optimization target; it is durable evidence used to make better research decisions and to explain why an algorithm does or does not improve.

The old term **Graph Policy** mixed two different responsibilities:

1. governing a fair, auditable experiment graph;
2. deciding what scientific direction to explore next.

This specification separates them.

| Authority | Owns | Does not own |
| --- | --- | --- |
| **Research Graph Protocol** | graph provenance, comparable evaluation, stage gates, evidence requirements, resource boundaries, deterministic eligibility, and human decision points | scientific hypotheses or a fixed exploration direction |
| **Agent Search Policy** | hypotheses, experiment portfolio with each experiment's Parent and change, slot allocation, follow-up direction, and, as a separate decision at each prescribed boundary, the Anchor within the frozen Eligible Shortlist | scores, seed panels, oracle budgets, shortlist eligibility, stage gates, or human-only actions |
| **Human Control** | lineage selection, audit rationale, optional one-round context, stopping deep research, the node Finetune refines, stopping Finetune, final nomination, and adjustable future budgets | rewriting completed evidence or retroactively changing a frozen round |

The graph therefore remains useful, but as an experimental provenance and governance structure rather than a prescriptive search tree. The protocol keeps research comparable and recoverable; the agent generates the local search strategy from the current node, the selected lineage, historical experiments, and Curate findings.

The end-to-end campaign is:

```text
A. Discovery
   the screen
     16 diverse method lineages
     root + first Improve, both successful on seed 0
     Top 8 receive two additional Search Seeds
     Top 4 by three-seed mean are the finalists
   free improvement of the finalists
     no Blueprint, no Layer
     four sibling experiments per wave, three Search Seeds per Child
     the Anchor selected after each wave
     a configured, finite Child budget per finalist
                  |
                  v
Human gate: awaiting_human_selection
   choose one lineage + record an audit-only rationale
                  |
                  v
B. Human-guided Research in Depth
   no Layer Blueprint
   the Search Policy arranges each experiment's Parent and change, round by round
   research portfolio scales with assigned GPUs
   the Anchor is selected only at an ended exploration window
                  |
                  v
Human gate: awaiting_finetune_selection
   a human stops deep research and selects one Algorithm Node
                  |
                  v
C. Finetune
   a Blueprint decomposes the selected node and plans its refinement
   improve one functional Layer at a time, along the selected node's branch
   four sibling experiments per active-Layer wave, three Search Seeds per Child
   new Children only; the selected node and all earlier records are untouched
                  |
                  v
Human gate: awaiting_final_nomination
   a human nominates one Algorithm Node
                  |
                  v
Hidden confirmation evaluation
```

Research in Depth is not a finalization or consolidation stage. It is the least structurally constrained research stage and remains open until a human stops it.

## 2. Design corrections

### 2.1 Ambiguous policy ownership

A monolithic Graph Policy would either constrain research too heavily or silently allow the agent to change evaluation rules. This specification keeps evaluation and lifecycle rules deterministic while allowing the Agent Search Policy to change every round.

### 2.2 Score-only Parent selection

The highest score answers which evaluated algorithm currently leads. It does not by itself identify the cleanest inheritance base or the node with the best supported next questions. Anchor selection must consider reliable score evidence, mechanism attribution, complexity, compatibility with the next research scope, and remaining headroom.

### 2.3 Single-seed optimism

A lucky point estimate can become a long-lived Parent. Search decisions after the Discovery screen therefore use three matched Search Seeds and rank by their arithmetic mean.

### 2.4 Parent overload

The old `research_parent` implicitly represented code inheritance, experimental comparison, and strategic endorsement. The new Parent has one strict meaning: the implementation inherited by a Child and the baseline against which that Child's coherent mechanism is evaluated. Anchor represents the temporary strategic choice.

### 2.5 Score-only intent

A predicted score increase cannot distinguish mechanism failure from a useful negative result. Every experiment pre-registers a causal Research Intent and separately records mechanism evidence and Anchor eligibility.

### 2.6 Additive ratchet

Repeated improvement can accumulate unrelated functions. The specified campaign uses one coherent mechanism per Child, sibling comparisons, complexity evidence, and regular ablation to remove unsupported behavior.

### 2.7 Unused analysis

Findings and applicability conditions must influence future planning. Curate becomes an immutable evidence ledger exposed to the research agent, not an authority that selects an Anchor.

## 3. Canonical model

### 3.1 Algorithm Node and Code Hash

An **Algorithm Node** is one executable algorithm with one effective source identity and one Research Intent. Its required identity is:

```text
node_id
parent_id
lineage_id
code_hash
```

Its required payload is:

```text
evaluations
research_intent
mechanism_result
anchor_eligibility
```

The identifiers have separate purposes:

- `node_id` is the stable graph address used by tickets, reports, Curate, and human selection;
- `parent_id` records the single inheritance edge;
- `lineage_id` keeps one method family's history and Development budget together;
- `code_hash` is computed automatically from the effective source and verifies that replicas evaluated identical code.

`code_hash` replaces the ambiguous name `source_fingerprint`. It is an integrity key, not a manually assigned research identity. Research Intent is embedded in the node and has no separate ID in the initial implementation.

### 3.2 Evaluation Replica

An **Evaluation Replica** is one independent evaluation of an Algorithm Node under one seed. It adds evidence; it is not a research Child.

```text
node_id
seed
execution_status
macro_score
per_task_scores
oracle_receipt
resource_receipt
logs_and_artifacts
```

Within one frozen campaign snapshot, replica uniqueness is:

```text
code_hash + seed
```

Re-running the same Code Hash and seed is recovery. It cannot be counted as an additional independent seed.

### 3.3 Method Lineage, Parent, Child, and Anchor

A **Method Lineage** begins at one Discovery root. Discovery and Development preserve its method identity; Research in Depth preserves ancestry and investment while allowing declared method replacement.

A **Parent** is the Algorithm Node whose full implementation a Child inherits.

A **Child** differs from its Parent by one coherent, pre-registered mechanism. A bundled set of unrelated modifications must be split into separate experiments.

An **Anchor** is the Parent retained for the next Sibling Wave or deep-research round. It is selected for supported future development, not defined as the highest single result.

The graph remains single-parent. Cross-lineage evidence may inspire a new hypothesis, but code from an unselected lineage is not silently merged into the active lineage.

### 3.4 Sibling Wave

A **Sibling Wave** is a bounded set of Children sharing one Anchor and one open research scope. The Anchor remains frozen until the wave closes.

An Anchor decision occurs only after:

1. every required Child evaluation reaches a terminal state;
2. Mechanism Result and Anchor Eligibility are calculated;
3. Curate records the new evidence;
4. the protocol creates an Eligible Shortlist;
5. the Anchor Selector returns a valid decision or abstains;
6. deterministic validation accepts the decision or applies fallback.

### 3.5 Research Ticket and Execution Slot

A **Research Ticket** is a planned action: create a Child, run an ablation, collect missing replica evidence, or repair a failed execution.

An **Execution Slot** is one GPU-backed worker that runs at most one Evaluation Replica at a time. The two quantities must not be conflated:

- one Child normally produces three replica jobs;
- one slot executes those jobs one at a time;
- multiple slots improve concurrency but do not change the required evidence;
- no slot permanently belongs to a lineage, role, or research direction.

In Research in Depth, the number of concurrently active investigation tickets scales with available slots. The underlying replica queue may be larger than the slot count.

### 3.6 Layer Blueprint and Layer

A **Layer Blueprint** is a method-specific decomposition of the complete algorithm workflow, not a generic list of research topics. It shows how information and control move through functional Layers and in what dependency order those Layers can be improved.

Typical Layers may include:

```text
Methodology or system architecture
    -> Generative model
    -> Surrogate model
    -> Acquisition or search policy
    -> Integration and ablation
```

These names are examples rather than a mandatory template. A method without a surrogate omits that Layer; a method with retrieval, simulation, filtering, memory, or another essential stage represents those instead.

During Development, one Layer is active per Method Lineage. Children remain complete end-to-end algorithms, but their one coherent change is scoped to the active Layer. Non-active implementations and their declared interfaces remain frozen so the result is attributable.

## 4. Authority boundaries and invariants

### 4.1 Research Graph Protocol

The protocol may:

- validate nodes, replicas, Research Intents, and agent decisions;
- enforce matched Search Seeds and equal oracle budgets for comparable nodes;
- calculate aggregate evidence and stage gates;
- construct the deterministic Eligible Shortlist;
- enforce lineage budgets and human-only transitions;
- schedule accepted work onto available resources.

The protocol may not prescribe the scientific content of a hypothesis or force a fixed long-term research direction.

### 4.2 Agent Search Policy

The research agent may:

- choose evidence-supported questions and Anchors from the allowed set;
- create Research Intents and method-specific experiments;
- choose the current research portfolio from the evidence: new interventions, probes or ablations that answer a stated question, replication, and recovery, with no target mix;
- revise its local plan after every completed round;
- use or decline a Round Injection with a recorded reason.

The agent may not alter scores, seeds, oracle budgets, completed evidence, stage quotas, eligibility rules, or human-only actions.

Agent Search Policy is an output of each planning cycle, not a permanent global configuration. Its rationale is persisted for audit, then superseded by the next evidence-conditioned plan.

### 4.3 Human Control

Only a human may:

- select the Method Lineage that enters Research in Depth;
- record the audit-only Selection Rationale for that choice;
- create, revise, or remove an optional persistent Research Brief at a frozen boundary;
- create, revise, or clear optional must-preserve constraints at a frozen boundary;
- submit advisory Round Injection context;
- change human-adjustable future budgets;
- continue after saturation warnings;
- stop Research in Depth;
- nominate the final Algorithm Node.

A human action cannot rewrite completed observations or change the rules of an already frozen round.

### 4.4 Non-negotiable invariants

1. The research graph is single-parent.
2. One Algorithm Node represents one Code Hash and one Research Intent.
3. Seed evaluations are Evaluation Replicas, not Children.
4. One Child contains one coherent mechanism relative to its Parent.
5. Comparable nodes use the same Search Seed panel and oracle budget.
6. Search ranking is mean-first; standard deviation and per-task results remain visible evidence rather than becoming a hidden composite score.
7. Confirmation Seeds are invisible during search.
8. Curate records evidence but cannot select an Anchor, close a Layer, or modify a score.
9. An LLM may select an Anchor only from a deterministic Eligible Shortlist.
10. A Round Injection is advisory context for one round and never reserves a ticket automatically.
11. Research in Depth has no automatic stopping rule.
12. Execution Slot count is derived from assigned GPUs; it changes throughput, not graph semantics or evidence requirements.
13. Selection Rationale is audit-only metadata and is never scientific planning input.
14. Research Brief and must-preserve constraints are optional; their absence cannot block entry into Research in Depth.

## 5. Evaluation and resource protocol

### 5.1 Search Seeds

The initial Search Seed panel is:

```text
seed 0
seed 1
seed 2
```

Discovery uses seed 0 for broad screening, then adds seeds 1 and 2 for the Top 8. Every comparable Development and Research-in-Depth Child uses all three seeds.

Primary ranking is:

```text
macro_mean = arithmetic mean of seed-level macro scores
```

Required supporting evidence is:

```text
macro_std
individual seed scores
per-task means
per-task standard deviations
paired per-seed delta versus Anchor
```

There is no separate “replicated reliable score” formula and no weighted potential score.

### 5.2 Oracle-budget fairness

Comparable Algorithm Nodes receive the same oracle-call budget, public inputs, scoring procedure, seed panel, and evaluator version. A longer wall-clock allowance in Research in Depth must not grant additional oracle calls.

Oracle receipts are stored per replica. A result that exceeds or cannot prove compliance with the budget is ineligible for ranking and Anchor selection.

### 5.3 Oracle feedback batch

Oracle suggestion batch size controls feedback frequency, not total oracle budget. The campaign profile is:

```text
Discovery:        exactly 10 suggestions per oracle round
Development:      exactly 10 suggestions per oracle round
Research in Depth: Agent chooses one of [1, 2, 5, 10] per frozen profile epoch
```

The Agent chooses the C-stage value when opening a frozen profile epoch. The Anchor and every Child compared inside that epoch inherit the same value, which is recorded in the campaign snapshot, Research Intent, and every replica receipt. A smaller batch creates more sequential suggest-observe rounds while retaining the same total oracle-call budget.

Changing batch size later opens a new profile epoch and requires another three-seed Anchor baseline before new comparisons. Dynamic batch schedules within one Algorithm Node may be introduced later only as an explicit, separately controlled mechanism experiment.

Because C uses a more permissive interaction profile, the human-selected B-stage Anchor receives a fresh three-seed baseline under the first C-stage timeout and batch profile before new C Children compete with it. Hidden confirmation uses the final selected node's frozen C profile.

### 5.4 Task reliability

An Anchor-eligible node must not show a material regression on a non-degenerate task. Task-level regression margins are calibrated from an initial multi-seed noise study and frozen in campaign configuration. Editing agents cannot choose them.

Degenerate tasks remain visible but do not create impossible gates. Their classification is evidence-based and versioned.

### 5.5 Stage compute profiles

Depth comes from more frequent oracle feedback and a larger but controlled runtime allowance.

- one Evaluation Replica uses one GPU;
- additional assigned GPUs create additional Execution Slots and therefore more concurrency;
- Discovery and Development use the campaign's base task timeout;
- Research in Depth uses exactly 2.0 times the campaign's base task timeout;
- the node timeout is derived from prepare timeout, task count, per-task timeout, and a cleanup margin;
- campaign settings are validated and frozen before execution rather than embedded in Python or shell scripts;
- multi-GPU execution for one replica is out of scope unless a future algorithm explicitly requires and fairly benchmarks it.

There is no separate `agent_research_wall_time` in the initial design. Agent planning and editing remain part of the research workflow; the concrete evaluator controls are the oracle batch contract, per-task timeout, prepare timeout, and derived node timeout.

Compute escalation is declared in campaign settings without coupling scientific policy to a hard-coded machine value. The campaign records the normalized settings and their content hash with every replica.

### 5.6 Confirmation Seeds

Three Confirmation Seeds are reserved before the campaign starts. Their identities are unavailable to research agents, Anchor Selector, Curate, and search-stage reports.

After the human stops Research in Depth:

1. the human nominates one eligible Algorithm Node;
2. its exact Code Hash runs once on each Confirmation Seed;
3. the campaign reports mean, standard deviation, and per-task results;
4. the campaign locks and cannot tune against those results.

Continuing after failed confirmation requires a new campaign with a fresh hidden seed set.

## 6. Stage A — Discovery

### 6.1 Fixed research budget

```text
discovery_lineage_budget = 16
discovery_top_k = 8
discovery_finalist_count = 4
discovery_improvement_budget = 12
discovery_improvement_wave_size = 4
```

These counts freeze when Discovery starts; a human may change the improvement budget at a settled round boundary. GPU count affects scheduling speed only.

### 6.2 Required root pair

For each of the sixteen Method Lineages:

1. Idea proposes a meaningfully different algorithmic method.
2. Draft creates its root Algorithm Node: the base paper's method as published.
3. The root runs on seed 0 and must finish `ok`.
4. Analyze records its mechanism and score evidence.
5. Improve implements Idea's redesign on that root; the redesign may combine
   other papers' mechanisms with the base paper's loop.
6. The Improve Child runs on seed 0 and must finish `ok`.
7. Analyze and Curate record the paired result: the redesign against its source.

The Improve cannot start before the root succeeds. A failed attempt enters Debug/recovery and does not satisfy the pair. Cumulative recovery attempts are recorded for audit only: they cannot make the lineage nonviable, create a replacement lineage, or advance or end a stage. Normal repair, retries and per-execution timeouts remain in force. The legacy `recovery_attempt_limit` setting is accepted but ignored. Discovery requires sixteen successful root-plus-Improve pairs; crashed nodes do not count toward the quota.

Each lineage contributes one representative:

```text
representative = higher seed-0 score of root and first Improve Child
```

The root-to-Improve delta remains evidence but is not a hidden selection bonus.

### 6.3 Top 8 and Top 4

The eight representatives with the highest seed-0 macro score receive seeds 1 and 2.

After all three replicas complete:

```text
Top 4 finalists = highest three-seed macro means
```

No Anchor selection is asked for at this shallow gate. Mean ties use the deterministic simplicity rules defined for fallback selection.

### 6.4 Discovery completion

Discovery is complete only when:

- sixteen lineages have an `ok` root and `ok` first Improve;
- all required seed-0 analyses are terminal;
- all Top 8 representatives have complete three-seed bundles;
- the Top 4 decision and rejected alternatives are persisted;
- no Confirmation Seed has been used.

That completes the screen. Discovery itself is complete when every finalist has also spent its improvement budget (Section 6.5).

### 6.5 Free improvement of the finalists

The finalists stay in Discovery. No Blueprint is written and no Layer is declared before the human gate.

Each finalist lineage receives `discovery_improvement_budget` Children, spent in Sibling Waves of `discovery_improvement_wave_size`:

- every Child of a wave inherits the lineage's current Anchor, which starts as its screened representative;
- every Child makes one coherent, pre-registered intervention on all Search Seeds. The `improve` role chooses the change from the Parent's evidence; nothing but the one-intervention rule scopes it, and the lineage keeps its method;
- when a wave's Children are terminal, the protocol builds the lineage's Eligible Shortlist (Section 12.1) and asks the Search Policy for its Anchor selection (Section 12.2); the choice or the deterministic fallback becomes the Anchor of the next wave;
- a failed Child still spends one position of the budget.

A finalist that has spent its budget is `discovery_complete`. When every finalist is, the campaign enters `awaiting_human_selection`. A budget of zero sends the finalists to the human gate straight from the screen. A human may change the budget at a settled round boundary.

## 7. Sibling Waves and Layers (the mechanics Finetune uses)

Amended 2026-11-12: this section is no longer a stage. Its wave mechanics, without any Blueprint, are the finalists' free improvement in Discovery (Section 6.5). Its Blueprint and Layer mechanics are Finetune (Section 9A), where one Blueprint decomposes the one node a human selected, and the budgets are `finetune_wave_size` and `finetune_max_children`. Where the text below says "Development", "survivor" or "four lineages", read Finetune and its one selected node.

### 7.1 Independent Layer Blueprints

Each Top 4 survivor receives one independent Blueprint subagent.

Blueprint input includes:

- representative source and method description;
- root-to-Improve diff;
- three-seed evidence;
- Mechanism Result and Anchor Eligibility;
- relevant Curate observations and clusters;
- known dead ends and applicability conditions.

Blueprint output is:

```text
lineage_id
blueprint_version
method_thesis
workflow_inputs
workflow_outputs
workflow_layers
dependency_edges
development_order
planned_waves_by_layer
```

Each Layer declares:

```text
layer_id
layer_kind
role_in_method
inputs
outputs
upstream_dependencies
downstream_consumers
frozen_interfaces
open_mechanisms
research_questions
activation_observables
entry_rule
exit_rule
```

The Blueprint subagent derives Layers from the actual method and source. It must not create empty placeholder Layers merely to match the common Methodology–Generator–Surrogate–Acquisition example.

The dependency graph must be acyclic, and `development_order` must be a valid topological ordering. The plan has at most six four-Child waves because the lineage cap is twenty-four Children. Every required Layer receives at least one planned wave; optional Layers may be deferred with a recorded reason. If the raw workflow contains more than six stages, the Blueprint groups tightly coupled stages into research-relevant functional Layers instead of dropping stages or mirroring source files.

The Blueprint cannot edit source, select an Anchor, change survivor membership, or rewrite a historical version. If a structural result changes the workflow or a Layer interface, the Blueprint subagent creates a new version at a wave boundary, maps old Layers to the new graph, and preserves all budget already spent.

### 7.2 Layer-by-layer exploration across four lineages

All four survivors must be developed under the same Child cap and evaluation protocol.

Each Method Lineage activates one dependency-ready Layer at a time. Its latest Anchor is the integrated algorithm inherited from all earlier Layers. The active-Layer wave creates four siblings from that fixed Anchor; each sibling changes one coherent mechanism inside the active Layer while preserving every non-active Layer and declared inter-Layer interface.

Every Child is executed and scored as a complete end-to-end algorithm. Layer isolation controls what may change, not what is evaluated.

If a hypothesis genuinely requires an inter-Layer interface change, the agent must request a Blueprint revision or place the experiment in an explicit Integration Layer. It may not silently modify several Layers in an ordinary component wave.

Wave size is a research quantity and does not change with GPU count. The four lineages may be working on different Layers at the same time, and the scheduler may hold work for several lineages while only a subset is executing.

When at least four Execution Slots are available, each active lineage receives one runnable assignment before remaining slots are distributed. With fewer than four slots, a starvation guard rotates first priority across unfinished lineages. After coverage is satisfied, the agent may allocate slots according to evidence and records the rationale.

Every Child receives all three Search Seeds.

### 7.3 Wave-close sequence

For each lineage, a Development wave closes in this order:

1. complete all required replica evaluations;
2. calculate mean, standard deviation, per-task evidence, and paired deltas;
3. calculate Mechanism Result and Anchor Eligibility;
4. Curate records the new observations;
5. the protocol builds an Eligible Shortlist from the old Anchor and eligible siblings;
6. Anchor Selector chooses, retains, or abstains;
7. deterministic validation accepts the choice or invokes fallback;
8. the selected Anchor becomes the integrated inheritance base for the next wave or next Layer.

### 7.4 Layer progression

An Anchor promotion resets the active Layer miss counter but does not automatically close the Layer. The Blueprint's Layer exit rule decides whether another wave is needed.

If a wave produces no promotion, each conclusive non-promotable sibling counts as one miss. An inconclusive Child may receive one explicitly linked follow-up probe before it becomes a miss.

At eight consecutive misses:

```text
layer_status = exhausted
```

The next dependency-ready Layer opens after the current Layer satisfies its exit rule or reaches exhaustion. It inherits the latest integrated Anchor, so improvements accumulate through the workflow in dependency order. Curate evidence remains available across Layer transitions.

After component Layers close, the Blueprint runs its Integration and Ablation Layer when the method contains interacting parts. This Layer tests cross-Layer compatibility and removes mechanisms that no longer contribute; it does not permit an untracked bundle of changes.

### 7.5 Finetune budget and completion

```text
finetune_wave_size = 4
finetune_max_children = 24
```

The Child cap is human-adjustable before a frozen scheduling boundary. Historical snapshots remain immutable.

A lineage completes naturally when every required Blueprint Layer, including the Integration and Ablation Layer when applicable, closes. It completes by budget when it reaches the configured Child cap. The Blueprint may revise future wave allocation at a boundary, but cannot exceed six waves or erase consumed budget. Unused budget from an early-complete lineage is not transferred, preserving comparable opportunity across the four lineages.

Finetune ends when its one lineage is Blueprint-complete or budget-complete, or when a human stops it. It is frozen and the campaign enters:

```text
awaiting_final_nomination
```

No confirmation ticket may be created before a human nominates the final node. (The human gate that opens Research in Depth, `awaiting_human_selection`, now follows Discovery directly; see Section 6.5.)

## 8. Human selection gate

Each frozen lineage receives a read-only dossier containing:

1. current best Anchor;
2. three-seed mean, standard deviation, and individual scores;
3. per-task means and standard deviations;
4. change from the Discovery representative;
5. workflow decomposition, Layer status, and layer-by-layer Anchor history;
6. confirmed retained mechanisms;
7. Knowledge-only Findings;
8. refuted, exhausted, and inconclusive mechanisms;
9. ablation receipts;
10. source complexity and retained mechanism count;
11. remaining headroom supported by Curate evidence;
12. suggested deep-research questions;
13. node, seed, oracle, GPU, and wall-time usage;
14. an advisory cross-lineage comparison.

The human must supply:

```text
selected_lineage
selection_rationale
```

`selection_rationale` is a non-empty, audit-only explanation of why the human chose the lineage. It is stored with the human action but is excluded from Agent Search Planner and Anchor Selector inputs. It cannot reserve a Research Ticket, constrain a research direction, or act as a Research Brief.

The human may additionally supply:

```text
research_brief = null
must_preserve = []
```

An omitted `research_brief` normalizes to `null`; an omitted `must_preserve` normalizes to an empty list. A supplied Research Brief is persistent high-level guidance that states an objective or mechanism direction without prescribing a Layer Blueprint or fixed experiment sequence. Supplied must-preserve entries are validated persistent hard constraints and remain separate from the Research Brief.

The three unselected lineages become `frozen_not_selected`; their evidence stays searchable, but their code is not automatically merged. Research in Depth may start with only `selected_lineage` and `selection_rationale`.

## 9. Stage C — Human-guided Research in Depth

### 9.1 What remains fixed

Research in Depth keeps:

- one human-selected Method Lineage;
- the global campaign objective of producing a reliably high-scoring algorithm;
- an optional persistent high-level Research Brief when the human supplies one;
- optional validated must-preserve constraints when the human supplies them;
- the single-parent graph;
- equal oracle budgets and matched Search Seeds;
- evidence, shortlist, and Anchor-validation requirements;
- human-only stop and final nomination.

It removes:

- Layer Blueprint ordering;
- equal allocation across multiple lineages;
- automatic Layer exhaustion;
- fixed scientific lanes;
- automatic stopping.

### 9.2 Agent-generated search loop

At every planning boundary, the research agent performs:

```text
inspect global objective + current Anchor + optional Research Brief
    + must-preserve constraints + lineage dossier + Curate + recent results
    -> identify supported open questions
    -> generate a local Agent Search Policy
    -> create and justify the research portfolio
    -> schedule replica work on available Execution Slots
    -> analyze and Curate completed evidence
    -> select or retain the Anchor
    -> revise the next local policy
```

The local policy must cite observed evidence and explain why its chosen questions have development value. It is free to change direction when results invalidate the prior plan. When no Research Brief exists, the Agent derives its initial and subsequent directions from the global objective and accumulated selected-lineage evidence; it must not invent placeholder human guidance.

### 9.3 GPU-scaled research portfolio

At a frozen C-stage planning boundary:

```text
active_investigation_capacity = current execution_slot_count
```

This is the maximum number of temporarily active investigation positions, not a permanent batch of fixed roles. The agent may fill positions with new Children, ablation, missing replicas, or recovery. One Child can generate three replica jobs, so the replica queue may exceed the portfolio width; no more than `execution_slot_count` replicas execute simultaneously.

There is no planning prior or target mix of experiment types. A round may be all improvement and contain no ablation. Search Policy schedules an ablation only for a stated question (separating competing explanations, a retained component's contribution, or an interaction's attribution), recording the question, why existing evidence does not answer it, and which decision its result changes; an ablation that applicable evidence already answers is refused. Improve carries out its frozen improvement and does not add ablations of its own. A batch contains at most execution_slot_count tickets; a descendant waits for its evaluated and analyzed Parent and a later batch.

Every new Child contains one coherent intervention and runs on all three Search Seeds. Research in Depth may replace the complete method, including necessary coordinated changes; this establishes a joint effect and preserves the selected lineage's ancestry and investment. Literature review is triggered by stagnation, a progress blocker, literature-based positions, method changes or new external assets/dependencies. A stagnating Search Policy first records a bottleneck review with source elements mapped to positions. Improve may reuse that frozen review and declares basis, adoptions and deviations. Iterative Review and structured continuation govern follow-ups inside the shared exploration window, without a literature-specific limit. See [Candidate bundles](../candidate-bundles.md) and the improve contract for exact fields.

When opening the C-stage profile, the Agent selects one oracle suggestion batch from `[1, 2, 5, 10]`. Every Child inherits it, so feedback frequency changes without confounding sibling mechanism comparisons or changing the 300-call oracle budget. Before the first C round, the selected Development Anchor is re-evaluated on all three Search Seeds under that profile.

### 9.4 Round close and Anchor selection

An ended C-stage exploration window follows (internal batch closes stop after Curate/accounting):

```text
Analyze
  -> Curate
  -> deterministic Eligible Shortlist
  -> Anchor Selector
  -> deterministic validation or fallback
  -> next Anchor
```

Research in Depth uses exploration windows of at most 20 registered improve/ablation
nodes across all descendants. Batches obey only execution-slot capacity; there
are no width, depth, route or experiment-type quotas. Read `exploration_window` and existing
`research_state.approaches`. A non-Anchor Parent requires structured `continuation`
with result citations, interpretation, obstacle, concrete change, expected
observable and falsifier, true `testable_adjustment` and
`hard_constraints_satisfied`, and a `mechanism_change`. A refuted intervention
ends its prediction, not its route: the next Child may test a different mechanism
or intervene on the observed obstacle. Ending an approach or goal needs evidence
of the direction's own scope. Read
`docs/exploration-windows.md` for exact fields, counting and boundary handshakes.

Batch close performs Curate/accounting only. Formal selection occurs at window end.
There is no lifetime research admission ceiling; retain accounting and review triggers.

The selector receives the global objective, optional Research Brief, active must-preserve constraints, current evidence, Curate view, and active Round Injection. It receives no Blueprint and no Selection Rationale.

### 9.5 Human Round Injection

A Round Injection is optional advisory context for one round.

- it may influence the agent when relevant to the current evidence;
- it does not automatically become a ticket or replace the Anchor;
- the agent records `used`, `partially_used`, or `not_used` with a reason;
- it leaves active planning context after the round;
- it remains in immutable history for later interpretation;
- repeated influence requires a new injection or an explicit creation or revision of the optional Research Brief.

### 9.6 Ablation discipline

Each round must include one causal ablation or contribution probe when the current Anchor contains a retained mechanism whose contribution is not current. If every retained mechanism already has current evidence, the agent targets the least certain interaction or records why no meaningful ablation exists.

The round should expose both comparisons when applicable:

```text
new Child versus Anchor
ablation Child versus Anchor
```

If removing a mechanism does not materially reduce reliable score, Curate marks it removable. A later conservative ticket should remove it unless a documented dependency justifies retention.

### 9.7 Saturation and stopping

Curate may report saturation, and the agent may recommend stopping or extending. Neither action ends the stage.

Only a human may stop Research in Depth. The human then selects one eligible Algorithm Node for Finetune (Section 9A).

## 9A. Stage C — Finetune

Finetune refines one Algorithm Node. It is not further research: the method is the one the selected node implements.

**Entry.** After `stop_research_in_depth` the campaign waits at `awaiting_finetune_selection`. A round left open by the stop is recorded and closed first. The human action `select_finetune_node` names the node and an audit-only rationale. The node must belong to the selected lineage and hold complete Search Seed evidence with valid receipts in the current profile epoch; it need not be the formal Anchor.

**The branch.** The selected node keeps its record. It becomes the Anchor of a branch below it, and every refinement is a new Child on that branch. Nothing recorded before Finetune is edited, re-run or superseded.

**The profile.** Finetune keeps the profile epoch Research in Depth froze: the same oracle feedback batch, the same task timeout, the same Search Seeds and oracle budget. A Child is therefore directly comparable with the node it refines.

**The Blueprint.** The first Finetune round is one `blueprint` ticket on the selected node. The Blueprint divides the node into functional Layers and plans their refinement: `workflow_layers`, `dependency_edges`, `development_order` (the order the Layers are refined in) and `planned_waves_by_layer`, fitted to `finetune_max_children`. It is written once and revised only as Section 7.1 allows.

**The waves.** Each later round is one Sibling Wave of `finetune_wave_size` Children inside the active Layer (Sections 7.2-7.4). A Child changes one mechanism inside that Layer while every other Layer and its interfaces stay frozen. It may not replace the method or introduce a new external model; it may use or drop a model its node inherited. Each wave closes with the Search Policy's Anchor selection over the wave's Eligible Shortlist.

**Completion.** Finetune is finished when every Layer is closed or exhausted, when `finetune_max_children` is reached, or when a human applies `stop_finetune` at a settled boundary. The campaign then waits at `awaiting_final_nomination`; a human nominates one Algorithm Node, and hidden confirmation follows.

## 10. Research Intent and two-part evidence

### 10.1 Intent schema

Every Draft or Improve Child pre-registers:

```text
observed_bottleneck
mechanism
implementation_change
oracle_suggestion_batch_size
activation_observables
expected_score_effect
falsifier
applicability_conditions
used_evidence_node_ids
revisited_cluster
revisit_rationale
```

The intent is a causal claim: the change should implement a mechanism, the mechanism should alter an observable behavior, and that behavior may affect score. “Increase score” alone is not a valid Research Intent.

Minimum meaningful score effect is supplied by frozen stage policy after noise calibration. Editing agents do not invent it.

### 10.2 Stored result fields

The ambiguous names `activation_verdict` and `promotion_verdict` are replaced by two explicit fields:

| Evidence | `mechanism_result` | `anchor_eligibility` |
| --- | --- | --- |
| mechanism did not activate | `refuted` | `ineligible` |
| mechanism activated, but score is materially inferior or fails a task gate | `confirmed` | `rejected` |
| mechanism activated and score is reliably non-inferior or improved, with task gates satisfied | `confirmed` | `candidate` |
| evidence is insufficient | `inconclusive` | `inconclusive` |

`mechanism_result` answers whether the intended mechanism happened. `anchor_eligibility` answers whether the node has sufficient score and task evidence to compete for the next Anchor.

`knowledge_only` and `promotion_candidate` may be derived display labels; they are not additional stored verdict fields. A statistically equivalent simplification can therefore compete for Anchor selection, while a materially inferior but successfully activated mechanism remains Knowledge-only evidence.

## 11. Curate evidence ledger

### 11.1 Responsibility

Curate records findings that can guide what to do next. It:

- writes immutable observations keyed by Algorithm Node;
- groups related findings into stable Mechanism Clusters;
- updates append-only cluster summaries;
- exposes compact evidence views to agents and dossiers;
- preserves applicability conditions, failure causes, and Round Injection disposition.

Curate cannot select a Parent or Anchor, close a Layer, modify a score, change a Blueprint, or rewrite history.

### 11.2 Observation schema

The initial implementation uses `node_id` as the observation key and does not add a separate observation ID.

```text
node_id
parent_id
lineage_id
stage
blueprint_version
layer_id
mechanism_signature
research_intent
implementation_receipt
activation_evidence
mechanism_result
replica_scores
aggregate_score
anchor_eligibility
falsifier_status
applicability_conditions
possible_failure_causes
round_injection_disposition
```

Blueprint fields are null outside Development.

### 11.3 Mechanism Cluster

```text
cluster_id
stable_definition
node_ids
attempts
activation_confirmed_count
promotion_count
knowledge_only_count
refuted_count
inconclusive_count
best_mean_delta
first_seen_round
last_seen_round
applicability_summary
```

Curate processes only new observations and affected clusters at each close.

### 11.4 Reopening old evidence

A Knowledge-only or refuted cluster may be revisited only if:

- applicability conditions changed;
- the Parent mechanism stack materially changed;
- a new hypothesis explains the earlier failure;
- the mechanism is a prerequisite for a different causal claim; or
- a human Round Injection requests reconsideration.

The new Research Intent cites the old cluster and explains why the earlier result does not settle the new case.

## 12. Eligible Shortlist and Anchor selection

Amended 2026-11-12: there is no separate Anchor Selector role. The Search Policy selects the Anchor, as a request distinct from its planning request: `mode: anchor_selection`, answered with an `anchor_decision`. The prescribed boundaries are the close of a finalist's free-improvement wave in Discovery, an ended exploration window in Research in Depth, and the close of a Layer wave in Finetune. Everything this section says about the shortlist, the judgment, validation and the fallback holds unchanged; read "Anchor Selector" and "selector" below as the Search Policy in that mode. Two things keep the decisions apart: a planning answer (a portfolio) can never move the Anchor, and an Anchor selection can never plan an experiment. A Parent, which the Search Policy names per experiment in Research in Depth, is not the Anchor and promotes nothing.

### 12.1 Deterministic shortlist

The protocol, not the LLM, constructs the Eligible Shortlist. The strict equivalence layer requires:

- complete required replicas;
- valid Code Hash and resource/oracle receipts;
- acceptable task-level behavior;
- completed Mechanism Result and Anchor Eligibility;
- compliance with the active stage and scope.

Development retains its wave leader and five-node strict equivalence shortlist.

Research in Depth selects only at an ended exploration window, via
`reselect-anchor`, not at each batch close. One candidate pool holds the current
formal Anchor and every window-produced research node, including intermediates
and descendants. Require complete three-seed, valid-receipt, confirmed-mechanism,
same-epoch evidence. Read `window_selection.anchor_comparisons`: task regression
is material only when paired mean loss exceeds both the task margin and twice
the paired standard error. Task safety cannot be waived; Parent-relative
anchor_eligibility is not a separate gate. A candidate's mean may trail the
formal Anchor's by at most `score_tolerance` (0.03). `score_floor` stays fixed
however high the window's best score rises. Return `selection_evidence` with
`observed_facts`, `unverified_hypotheses` and known `evidence_node_ids`. A node
below the formal Anchor or the highest-scoring candidate also needs
`score_tradeoff` and a concrete `follow_up_test`. Every claim cites supplied
evidence. Fallback uses mean, source complexity and node ID. The two-Anchor
trial and potential-candidate protocol is retired: its actions are refused and a
selection it froze cannot change the Anchor. See `docs/exploration-windows.md`.

### 12.2 Selector judgment

The Anchor Selector receives:

```text
current_anchor
eligible_shortlist
stage
global_objective
active_layer
optional_research_brief
must_preserve
evidence_view       # candidate nodes and Mechanism Clusters
active_round_injection
```

`active_layer` is populated during Development and null during Research in Depth. `optional_research_brief` is null when the human has not supplied persistent guidance. Selection Rationale is retained in the human-action history and is not part of this selector payload.

It returns:

```text
action = select_anchor | keep_anchor | abstain
selected_anchor
rationale
retained_confirmed_mechanisms
clean_attribution
next_scope_compatibility
remaining_headroom
curate_findings_used
complexity_risk
enabled_next_questions
rejected_candidates
uncertainty
injection_disposition
selection_evidence  # required at a Research-in-Depth window boundary
```

Research in Depth selects only at an ended exploration window, via
`reselect-anchor`, not at each batch close. One candidate pool holds the current
formal Anchor and every window-produced research node, including intermediates
and descendants. Require complete three-seed, valid-receipt, confirmed-mechanism,
same-epoch evidence. Read `window_selection.anchor_comparisons`: task regression
is material only when paired mean loss exceeds both the task margin and twice
the paired standard error. Task safety cannot be waived; Parent-relative
anchor_eligibility is not a separate gate. A candidate's mean may trail the
formal Anchor's by at most `score_tolerance` (0.03). `score_floor` stays fixed
however high the window's best score rises. Return `selection_evidence` with
`observed_facts`, `unverified_hypotheses` and known `evidence_node_ids`. A node
below the formal Anchor or the highest-scoring candidate also needs
`score_tradeoff` and a concrete `follow_up_test`. Every claim cites supplied
evidence. Fallback uses mean, source complexity and node ID. The two-Anchor
trial and potential-candidate protocol is retired: its actions are refused and a
selection it froze cannot change the Anchor. See `docs/exploration-windows.md`.

### 12.3 Validation and fallback

The protocol rejects a selector result if:

- the selected node is outside the shortlist;
- required evidence references are missing or invented;
- the result changes a stage, Layer, budget, or score;
- a Round Injection is treated as automatically binding;
- the output violates the frozen schema.

On valid abstention or invalid output:

```text
fallback = highest three-seed macro mean among formally eligible candidates
```

Mean ties resolve by:

1. lower source complexity;
2. fewer retained mechanisms (Development only);
3. stable node identity.

## 13. Campaign state machine

Method Lineage states are:

```text
discovery_active
discovery_screened        screened out; not a finalist
discovery_improving       a finalist with improvement budget left
discovery_complete        a finalist that spent its budget; selectable at the human gate
frozen_not_selected
research_in_depth
finetune
finetune_complete
confirmation_pending
complete
```

The stages are `discovery`, `research_in_depth`, `finetune` and `confirmation`. Legal campaign transitions are:

```text
discovery                          (screen, then free improvement)
  -> awaiting_human_selection      human: select_lineage
  -> research_in_depth
  -> awaiting_finetune_selection   human: stop_research_in_depth, then select_finetune_node
  -> finetune
  -> awaiting_final_nomination     human: nominate_final_node (stop_finetune ends Finetune early)
  -> confirmation_pending
  -> complete
```

The snapshot carries `discovery_screen` (the finalists and the rejected alternatives) once the screen has run, and `finetune` (the lineage, the base node, Children and waves used, the completion reason) once Finetune has opened. A campaign recorded while Development was a stage keeps its `development` records and its `development_*` settings untouched; its `development_complete` lineages are selectable like `discovery_complete` ones, and its Development wave and Child budgets are read as its Finetune budgets.

There is no `finalization` or `consolidation` stage. Debug and recovery are ticket outcomes inside a stage, not new research stages.

## 14. Architecture and module seams

`graph_policy.py` remains the thin CLI and orchestration adapter. The implementation uses four deep modules. Internal records and helper functions stay beside the behavior that owns them instead of receiving one file per noun.

### 14.1 Campaign module

```text
plan(snapshot, evidence_view, agent_decision) -> immutable work plan
close_round(snapshot, completed_results, agent_decision) -> new snapshot
apply_human_action(snapshot, action) -> new snapshot
```

Owns the canonical campaign records and configuration, A/B/C state machine, quotas, Research Graph Protocol, deterministic shortlist and fallback, Layer counters, portfolio admission, and human-control revisions. Selection and human control remain internal seams because they have no independent caller or lifecycle.

### 14.2 Evidence module

```text
record(completed_result) -> node_id
view(scope, snapshot) -> immutable evidence view
```

Owns Algorithm Nodes, Evaluation Replicas, Code Hash uniqueness, score aggregation, Mechanism Result, Anchor Eligibility, Curate observations, Mechanism Clusters, and human dossiers. Registry and Curate are internal responsibilities of the same evidence lifecycle.

### 14.3 Agents module

```text
request(role, context) -> validated structured decision
```

Owns Blueprint, Agent Search Policy, Curate, and Anchor Selector dispatch plus schema and evidence-reference validation. Production subagents and a deterministic test fake are the two adapters at this seam; callers use the same interface for every role.

### 14.4 Execution module

```text
run(work_plan, assigned_resources) -> completed results
```

Owns bootstrap, GPU discovery, Execution Slots, replica queues, Slurm invocation, stage wall-time profiles, recovery, and resource receipts. It reports execution facts and never decides scientific merit.

### 14.5 File-creation rule

Do not create another top-level policy file merely because a new record or helper exists. Split one of these modules only after it has a genuinely independent interface, at least two real callers or adapters, and a separate reason to change. Private classes and internal test seams do not justify new production files.

## 15. Proposed file map

```text
graph_policy.py
    thin CLI and orchestration adapter

policy_core/campaign.py
    records, configuration, stages, graph protocol, selection, portfolios,
    and human actions

policy_core/evidence.py
    node registry, replicas, statistics, Curate ledger, clusters, and dossiers

policy_core/agents.py
    all research-agent dispatch, adapters, contracts, and validation

policy_core/execution.py
    bootstrap, slots, replica queue, Slurm execution, receipts, and recovery
```

Each role's prompt lives in its own agent file, one readable page that states the role's whole job; the exact rules behind a refused answer are written once per role and named under its "Read first":

```text
.claude/agents/<role>.md
src/tool/roles/<role>.md
```

A single JSON Schema uses `$defs` for each payload and keeps cross-payload references in one versioned artifact:

```text
schemas/research_protocol.schema.json
```

Tests live under one `tests/` tree and exercise the four module interfaces. The map intentionally omits packaging files such as `__init__.py` and private helpers.

## 16. Execution bootstrap

The new campaign does not include:

- `probe_candidate_isolation.py`;
- `isolation-cuda-*.json`;
- an `isolation_report_cuda` bootstrap argument;
- a separately reserved GPU isolation-probe job.

Candidate and Evaluator dependencies remain in separate environments. The Evaluator owns oracle calls, scoring, seed choice, and result validation. Candidate receives only public protocol inputs and permitted feedback.

Each active Execution Slot uses the ordinary Slurm resource boundary:

```bash
srun --exclusive --exact \
  --nodes=1 --ntasks=1 \
  --cpus-per-task=6 --mem=16000M \
  --gres=gpu:1 \
  <candidate-evaluation command>
```

Bootstrap consumes the campaign settings artifact, validates it through the Campaign module, records its content hash, creates the GPU-backed slots, and prepares Candidate and Evaluator environments. Python and shell scripts receive the normalized stage profile; they do not embed stage-specific batch sizes or timeout values. The first normal smoke evaluation validates the actual CUDA and Candidate-to-Evaluator path. A failed smoke is an execution failure, not an isolation certificate.

This is an explicit cooperative-Candidate trust model. Separate environments prevent dependency contamination, while `srun` limits resources rather than providing a hostile-code filesystem or network sandbox. Confirmation Seeds, evaluator implementation, credentials, and private evaluation artifacts remain outside Candidate-visible inputs and environment variables.

## 17. Configuration surface

```text
discovery_lineage_budget = 16
discovery_top_k = 8
discovery_finalist_count = 4
discovery_improvement_budget = 12     # Children per finalist; 0 disables free improvement
discovery_improvement_wave_size = 4

search_seeds = [0, 1, 2]
confirmation_seed_count = 3
oracle_budget_per_task = 300

suggestion_batch_size_by_stage =
    {discovery: 10,
     research_in_depth: {agent_choice: [1, 2, 5, 10]}}   # Finetune and confirmation keep the epoch's choice

assigned_gpu_ids = supplied by runtime or human
execution_slot_count = len(assigned_gpu_ids)
slot_cpu_cores = 6
slot_memory_mb = 16000
slot_gpu_count = 1
slot_resource_enforcement = slurm-exclusive-exact

finetune_wave_size = 4
finetune_max_children = 24
layer_consecutive_miss_limit = 8

anchor_equivalence_margin = calibrated value
task_regression_margins = calibrated values
minimum_mean_effect_by_stage = calibrated values

base_task_timeout_seconds = supplied by campaign settings
prepare_timeout_seconds = supplied by campaign settings
research_in_depth_timeout_multiplier = 2.0
task_timeout_seconds_by_stage =
    {discovery: base_task_timeout_seconds,
     research_in_depth, finetune, confirmation:
         base_task_timeout_seconds * research_in_depth_timeout_multiplier}
node_timeout_grace_seconds = supplied by campaign settings
node_timeout_seconds_by_stage =
    prepare_timeout_seconds
    + task_count * task_timeout_seconds_by_stage[stage]
    + node_timeout_grace_seconds

deep_research_soft_round_budget = optional warning threshold
```

These values arrive through one versioned campaign settings artifact. The Campaign module validates and freezes them; execution scripts consume the normalized values and must not duplicate numeric policy constants. Budgets, assigned GPUs, and human controls change only at frozen scheduling boundaries. Seed panels and hidden Confirmation Seeds cannot change within an active campaign.

Values marked `supplied` or `calibrated` are runtime campaign inputs, not references to another design document. Implement their schema, validation, persistence, and test fixtures as part of this specification. A production campaign cannot start until the required values are present, but their absence does not block implementation of the protocol.

Adding GPUs increases slots and concurrency. It does not alter completed evidence, stage quotas, Child caps, or per-node evaluation requirements.

## 18. Implementation sequence

### Milestone 1 — Make replicas first-class

- unpin seed execution;
- add Evaluation Replicas below Algorithm Nodes;
- compute Code Hash automatically and enforce Code Hash plus seed uniqueness;
- aggregate mean, standard deviation, per-task, and paired evidence;
- replace the legacy isolation probe with normal CUDA smoke execution.

Done when one Code Hash evaluated on seeds 0, 1, and 2 appears as one Algorithm Node with three replicas.

### Milestone 2 — Add causal intent and two-part results

- replace the score-only Improve effect contract;
- add protocol-supplied activation and score thresholds;
- update Draft, Improve, and Analyze contracts;
- persist Mechanism Result independently from Anchor Eligibility.

Done when all four result-matrix outcomes pass contract tests.

### Milestone 3 — Build Curate

- add immutable observation schema;
- add append-only Mechanism Clusters;
- add compact evidence views;
- dispatch Curate once per completed wave or round.

Done when Curate processes only new evidence and cannot mutate selection state.

### Milestone 4 — Implement Discovery

- schedule sixteen successful root-plus-Improve pairs;
- select one representative per lineage;
- add two replicas for the Top 8;
- select Top 4 by three-seed mean.

Done when a fixture campaign deterministically reaches exactly four survivors.

### Milestone 5 — Implement Blueprint and Development

- add the method-workflow Blueprint subagent and schema;
- validate functional Layers, interfaces, dependency edges, topological Development order, and six-wave budget fit;
- add four-lineage starvation protection;
- add one-active-Layer, four-sibling waves with frozen non-active interfaces and full end-to-end evaluation;
- add Blueprint revision at wave boundaries and an Integration/Ablation pass when applicable;
- add Layer miss counters and configurable 24-Child cap;
- generate comparable lineage dossiers.

Done when all four lineages receive equal research opportunity and close naturally or at their cap.

### Milestone 6 — Implement Anchor selection

- add deterministic shortlist artifacts;
- add constrained Anchor Selector contract;
- validate cited evidence and selected IDs;
- add mean-first fallback and tie rules;
- persist selected and rejected rationales.

Done when an invalid LLM decision cannot escape the shortlist and replay produces the same fallback.

### Milestone 7 — Implement Research in Depth

- add required human lineage selection plus audit-only Selection Rationale;
- make Research Brief and must-preserve constraints optional, normalized, and mutable only at frozen boundaries;
- freeze unselected lineages;
- add Agent Search Planner and GPU-scaled active portfolio;
- derive Agent Search Policy from the global objective and selected-lineage evidence when no Research Brief exists;
- add C-stage Agent choice from `[1, 2, 5, 10]` and persist it in a frozen profile epoch plus replica receipts;
- pass stage batch and timeout profiles from campaign settings instead of script constants;
- re-evaluate the selected Anchor under the C-stage profile before the first C Child;
- add flexible default roles and recorded reallocation;
- add one-round advisory injections;
- add round-level ablation discipline and saturation warnings;
- prevent automatic stop.

Done when the agent freely controls scientific direction inside the protocol, while only a human can enter or stop the stage.

### Milestone 8 — Add hidden confirmation

- isolate Confirmation Seeds from every search component;
- add human final-node nomination;
- prevent post-confirmation tuning inside the campaign;
- generate the final reliability report.

Done when no search artifact reveals hidden seeds and confirmation locks the campaign.

## 19. Verification strategy

### 19.1 State-machine tests

Cover every legal and illegal transition:

- Discovery start and frozen quotas;
- root before first Improve;
- Top 8 and Top 4 gates;
- Development wave formation and close;
- method-specific workflow decomposition without mandatory placeholder Layers;
- one active Layer per lineage and frozen non-active interfaces;
- valid dependency order and Anchor inheritance across Layer transitions;
- rejection of silent multi-Layer changes;
- Blueprint revision after a declared interface change;
- Anchor promotion and retention;
- Layer exhaustion after eight consecutive misses;
- lineage completion at the Child cap;
- mandatory human gate before Research in Depth;
- successful Research-in-Depth entry with only a selected lineage and Selection Rationale;
- normalization of an omitted Research Brief to null and omitted must-preserve constraints to an empty list;
- frozen-boundary enforcement for creating, revising, or removing optional persistent guidance;
- Round Injection expiration;
- human-only stop;
- confirmation lock.

Replay fixtures with one, two, four, and eight Execution Slots. Stage decisions and evidence requirements must remain invariant; scheduling order, C-stage concurrency, and elapsed time may differ.

### 19.2 Selection tests

Include cases where:

- highest point score is not the highest mean;
- mean leader has a task-level regression;
- selector validly chooses a lower-mean equivalent node;
- selector invents evidence or selects outside the shortlist;
- selector abstains;
- mean ties require simplicity fallback;
- retaining the current Anchor is correct.

### 19.3 Evidence tests

Cover:

- mechanism refuted;
- mechanism confirmed but Knowledge-only;
- mechanism confirmed and eligible;
- inconclusive evidence and one linked follow-up probe;
- replica recovery without double-counting;
- oracle-budget receipt validation;
- accepted C-stage batches of 1, 2, 5, and 10 with the same total oracle budget;
- rejection of undeclared, mid-epoch, zero, or oversized batch changes;
- C-stage Anchor re-baselining before cross-profile comparison;
- cluster reopening with and without a changed condition;
- append-only cluster updates.

### 19.4 Agent-contract tests

Validate every schema against:

- a production-shaped valid fixture;
- missing or invented evidence references;
- stale Blueprint versions;
- bundled unrelated mechanisms;
- attempts to treat Selection Rationale as scientific planning context;
- absent, present, revised, and removed optional Research Briefs;
- placeholder guidance invented when no Research Brief exists;
- persistent Round Injection attempts;
- Curate attempts to select an Anchor;
- Agent Search Policy attempts to change seeds, budgets, or stage.

Tests assert through module interfaces rather than private helpers.

### 19.5 Scheduling and bootstrap tests

Verify:

- assigned GPU IDs produce the same number of Execution Slots;
- each slot runs at most one replica;
- one-GPU runs execute queued tasks sequentially;
- changing GPU count changes throughput but not decisions;
- timeout and batch profiles come from campaign settings with no stage literals in execution scripts;
- the C-stage task timeout is exactly 2.0 times the configured base;
- the node timeout is derived from the frozen task count and timeout profile;
- the normal smoke path detects CUDA or protocol failure;
- no isolation-report artifact or argument is required.

## 20. Operational reports

Every wave or round report answers:

1. Which Algorithm Nodes and replicas ran?
2. Which mechanisms activated?
3. Which findings were Knowledge-only, refuted, or inconclusive?
4. Which nodes became eligible for the Anchor shortlist?
5. Why did the selector choose or reject each candidate?
6. Which Curate findings shaped the Agent Search Policy?
7. Which ablation or contribution probe ran?
8. Did source complexity and retained mechanism count rise or fall?
9. Was an optional Research Brief or must-preserve constraint active?
10. How was a Round Injection used or declined?
11. How were Execution Slots allocated?
12. Which oracle batch and stage timeout profile applied?
13. What node, seed, oracle, GPU, wall-time, and Child budgets remain?

Reports keep these labels distinct:

```text
search mean leader
current Anchor
Method Lineage survivor
human-selected deep-research lineage
human-nominated final Algorithm Node
confirmation result
```

## 21. Main risks and controls

### Protocol quietly becomes a scientific policy

Control: keep scientific hypotheses and portfolio choices in Agent Search Policy; keep the protocol limited to admissibility, evidence, lifecycle, resources, and human gates.

### Agent autonomy changes evaluation rules

Control: seeds, oracle budgets, score computation, stage profiles, shortlist eligibility, and human-only transitions are frozen outside the agent contract.

### Anchor Selector becomes a disguised score selector

Control: Research in Depth offers one candidate pool whose score floor is fixed relative to the formal Anchor; presentation is not score-ordered; the selector cites attribution, complexity, next-scope compatibility and concrete follow-up questions.

### Anchor Selector invents future potential

Control: a window selection separates observed facts from untested hypotheses, and choosing a lower-scoring node requires its score trade-off and a concrete follow-up test. Every rationale cites supplied nodes, findings, active Blueprint questions, the global objective or optional Research Brief guidance.

### Development becomes unfair

Control: four lineages keep equal Child caps and matched evaluations; starvation protection gives each active lineage service; unused budget is not transferred.

### Blueprint becomes a generic component checklist

Control: derive Layers from each method's real workflow, require explicit inputs, outputs, and dependency edges, and reject irrelevant placeholder Layers.

### Layer isolation misses important interactions

Control: permit versioned Blueprint revision for declared interface changes and require an Integration/Ablation Layer when components interact, while retaining one coherent change per Child.

### Discovery kills methods on one lucky seed

Control: Top 8 is deliberately broad and Top 4 requires three-seed means. The required root-plus-Improve pair also tests immediate developability.

### Research in Depth accumulates functions

Control: one coherent mechanism per Child, contribution probes, ablation receipts, removable-mechanism status, and complexity-aware Anchor rationale.

### Slot count changes the research semantics

Control: GPU count controls concurrency only. Stage quotas, seed requirements, oracle budgets, wave size, and historical evidence do not depend on slots.

### Longer C-stage runtime creates unfair comparisons

Control: establish a new three-seed baseline for the selected Anchor under the frozen C-stage profile, compare C nodes only inside that profile, and keep oracle budgets equal. Record stage profile and resources in every replica receipt.

### Smaller oracle batches become an untracked source of improvement

Control: freeze one allowed batch size for the Anchor and all Children in a C profile epoch, store it in snapshots, Research Intents, and replica receipts, and require a new Anchor baseline whenever the profile changes.

### Removed isolation probe is mistaken for a security sandbox

Control: document the cooperative-Candidate trust model, retain separate Candidate and Evaluator environments, keep private material out of Candidate-visible state, and use exclusive Slurm resource enforcement. Untrusted third-party code requires a real sandbox or renewed isolation audit.

### Human Injection becomes persistent policy

Control: scope it to one round, record its disposition, and require a new injection or explicit creation or revision of the optional Research Brief for continued influence.

### Selection Rationale becomes a hidden Research Brief

Control: persist Selection Rationale only in the human-action audit record and exclude it from Agent Search Planner, Anchor Selector, and Research Ticket generation inputs.

### Confirmation becomes another tuning set

Control: hide seed identities, lock the campaign after confirmation, and require a fresh campaign after failure.

## 22. Acceptance criteria

Implementation is complete when:

- the term Graph Policy no longer conflates protocol governance with Agent Search Policy;
- no seed rerun appears as a research Child;
- no post-screening Anchor decision relies on one seed;
- all comparable nodes have matched seeds and oracle budgets;
- every promoted Child has confirmed mechanism evidence and complete eligibility evidence;
- Knowledge-only findings remain searchable without automatic promotion;
- Discovery produces sixteen successful pairs, replicates Top 8, and retains exactly four survivors;
- four Development lineages receive equal bounded opportunity;
- each Development Blueprint represents the method's actual end-to-end workflow and dependency order;
- Development improves one active functional Layer at a time while evaluating the complete algorithm;
- every next Layer inherits the latest integrated Anchor, and cross-Layer changes require an explicit Blueprint revision or Integration Layer;
- the campaign pauses for human lineage selection after Development;
- Research in Depth can start with only a selected lineage and audit-only Selection Rationale;
- omitted Research Brief and must-preserve fields normalize to null and an empty list without blocking the stage transition;
- Research in Depth runs without a Blueprint and lets the agent derive and revise scientific direction from the global objective and accumulated evidence;
- an explicitly supplied Research Brief remains optional persistent guidance and can change only at a frozen planning boundary;
- Selection Rationale is persisted for audit but excluded from scientific planning and Anchor-selection inputs;
- the Agent chooses a recorded C-stage oracle batch from `[1, 2, 5, 10]`, shared by all nodes in one profile epoch, while retaining the 300-call budget;
- the selected Anchor is re-baselined under the C-stage profile before comparison;
- C-stage task timeouts are fixed by campaign policy at 2.0 times the supplied base and node timeouts are derived;
- execution scripts contain no stage-specific batch or timeout policy constants;
- C-stage active capacity follows assigned GPUs without changing graph semantics;
- every Anchor decision is shortlist-constrained and auditable;
- regular ablation prevents unsupported mechanism accumulation;
- Round Injections are advisory and one-round scoped;
- only a human can enter, stop, and nominate the final node;
- final claims use hidden Confirmation Seed results;
- `graph_policy.py` is an adapter rather than the location of all campaign rules;
- the legacy GPU isolation probe is absent from the new bootstrap path.
