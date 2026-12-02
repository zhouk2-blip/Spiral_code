# SPIRAL · Multi-lineage search for molecular optimizers

SPIRAL searches for a de novo molecular optimization **algorithm**. Each lineage
starts with a different optimizer design. After the roots are evaluated, Search
Policy chooses where to run the next experiment using scores, decision traces
and open hypotheses from across the campaign.

The benchmark has five GuacaMol and PMO tasks. Each task gets 300 valid, unique
oracle calls, including ten fixed initial molecules. On one seed, `val_score`
is the mean of the five final Top-1 scores. The search score of an optimizer is
the mean of its `val_score` across the shared Search seeds.

![SPIRAL workflow from Idea and Draft through repeated Parent selection, parallel experiments, shared evidence and final confirmation](docs/design/proposed-multilineage.png)

## How a campaign works

### Initialize the lineages

The researcher sets the campaign question and the number of lineages. Idea
proposes a distinct optimizer design and an initial hypothesis for each lineage.
Draft implements the full design as its root. The Evaluator scores each root on
the screening seed, then completes the same Search seed panel for every root.
This gives Search Policy a common basis for its first choice.

### Select one Parent and run parallel experiments

At each closed round, Search Policy sees measured nodes across **all** lineages,
their scores and mechanism findings, previous selections and each Parent's
remaining rounds. It selects **one code Parent for the whole round** and cites
the evidence behind its choice. It can deepen a Child of the previous Parent,
revisit an earlier node, or switch to a node in another lineage. Separately, it
records whether the round will **explore** an open question or **exploit** a
mechanism that earlier experiments support.

Search Policy assigns a distinct question to each execution slot. In each slot,
Improve registers a hypothesis and the decision change it predicts, then changes
one mechanism in a copy of the selected Parent. The resulting Children are
siblings and can run in parallel. The Evaluator scores each Child on the shared
Search seeds and records the decision traces that Analyze will inspect.

By default, a Parent can be selected in **three registered rounds** across the
campaign (`max_parent_rounds`). For example, a four-slot round tests four
sibling changes and spends **one** of that Parent's three opportunities. Resuming
the registered round uses the same opportunity. A measured Child has its own
allowance when it becomes eligible for selection.

### Interpret the result and choose again

Analyze compares each Child with its actual code Parent. It checks whether the
changed mechanism activated, whether it moved the predicted decisions, and how
the five task scores changed. Curate combines those findings with prior
experiments, records evidence for and against the affected claims, and proposes
the next test. Once Curate closes the round, Search Policy can act on that
evidence anywhere in the campaign.

### Confirm the nominated optimizer

At a settled search-round boundary, a human can nominate an eligible measured
node from any lineage with `nominate_final_node`. A node that has used all its
Parent rounds can still be nominated. If all Parents have exhausted their
allowances, the protocol opens the nomination gate. Confirmation freezes the
nominated optimizer, evaluates it on hidden Confirmation seeds, and locks the
campaign when evaluation is complete.

## Shared research record

| Record | What it answers |
| --- | --- |
| **Code lineages** | Which implementation did this experiment modify? Each Child has one actual code Parent. Its source, evaluation receipts, per-seed scores and decision traces identify what ran and how it performed. |
| **Hypothesis tree** | Which claim did the experiment test, and what did we learn? Tickets link to claims under the campaign question. Curate updates the affected claims and their ancestors with supporting evidence, counterexamples, uncertainty and the next test. A later experiment can draw on evidence from another lineage while retaining its own code Parent. |
| **Round history** | Why was this Parent selected at this point? `hypothesis_tree.search_rounds` records the Parent and lineage, the move, the explore/exploit strategy, the cited evidence and rationale, and the sibling questions and ticket IDs. |

Read the tree and selection history, find experiments attached to a claim, or
locate an optimizer's archived source and results with the following commands.
Replace the example identifiers with those from your campaign.

```bash
python3 src/protocol/graph_policy.py hypotheses --run-tag "$RUN_TAG"
python3 src/protocol/research_catalog.py --run-tag "$RUN_TAG" query --tree-node HYPOTHESIS_ID
python3 src/protocol/research_catalog.py --run-tag "$RUN_TAG" locate NODE_ID
```

For the record formats and role handoffs, see [campaign hypotheses](docs/hypothesis-tree.md).

## Running a campaign

Start from a clean checkout of `explore_exploit` inside a Slurm GPU allocation.
The commands below use the [example settings](config/campaign_settings.example.json).
For a new campaign, give the settings file and the launch command the same
unused `run_tag`, and set `research_question` to the question Idea should investigate.

```bash
RUN_TAG=example
bash server/bootstrap.sh run_tag="$RUN_TAG" settings=config/campaign_settings.example.json
python3 src/protocol/graph_policy.py status --run-tag "$RUN_TAG"
python3 src/protocol/graph_policy.py advance --run-tag "$RUN_TAG"
```

Carry out the work that `advance` returns, then call it again. For agent work it
returns a `task_spec`. The role uses `graph_policy.py task-input` to read its
pinned request and follow the references to the selected Parent, claims and
experiments. The [orchestrator guide](src/tool/program.md) describes the handoffs.

| Setting | Effect in the default `explore_exploit` workflow |
| --- | --- |
| `discovery_lineage_budget` | Number of independent Idea/Draft roots. The example starts 16 lineages. |
| `max_parent_rounds` | Maximum number of registered modification rounds per code Parent. Defaults to 3. |
| `search_seeds` | Shared evaluation panel for roots and Children. The example uses seeds 0, 1 and 2. |
| `assigned_gpu_ids` | Saved slot allocation. Inside Slurm, the protocol reads the allocated GPU count. At a closed-round boundary, the next plan gets one sibling question per available slot. |
| `slot_seed_concurrency` | Maximum concurrent seeds for one ticket within its slot. The example sets this to 3. The seeds share the slot's GPU and memory. |

Historical campaigns can continue with their frozen `staged` workflow. The
[orchestrator guide](src/tool/program.md) also documents those stage gates.

## Repository guide

| Location | Purpose |
| --- | --- |
| [Benchmark contract](src/tool/contract.md) and [Evaluator](src/evaluator/) | Oracle access, evaluation budget, seed handling, Candidate interface and score validation. |
| [Protocol CLI](src/protocol/graph_policy.py) and [multi-lineage policy](src/protocol/policy_core/multilineage.py) | Campaign commands, Parent eligibility and round registration. |
| [Agent prompts](.claude/agents/) and [role rules](src/tool/roles/) | Inputs, research decisions and handoffs for each role. |
| [Candidate runtime](src/candidate/) and [Candidate bundles](docs/candidate-bundles.md) | Inheritable optimizer code, registered offline assets and resolved dependencies. |
| [Slurm scripts](server/), [dashboard](src/dashboard/) and [site publisher](gitpush/) | Execution slots, live monitoring and publication of the research record. |
| [Project vision](docs/project-vision/README.md) and [research operations](docs/research-operations.md) | Research aims, catalog maintenance and experiment retrieval. |

## Campaign artifacts

The framework lives in this repository. Experiment archives stay on the server.
Replace `RUN_TAG` with the campaign's tag and `NODE_ID` with the optimizer's
node ID to locate a decision and its evidence.

| Path from the repository root | Contents |
| --- | --- |
| `runs/RUN_TAG/policy/settings.json`, `runs/RUN_TAG/policy/snapshot.json` | Frozen settings, current state, hypothesis tree and registered search rounds. |
| `runs/RUN_TAG/policy/plans/`, `runs/RUN_TAG/policy/reports/` | Frozen sibling tickets and round reports, including the Parent selection. |
| `runs/RUN_TAG/policy/nodes/`, `runs/RUN_TAG/policy/replicas/` | Algorithm Nodes and their per-seed evaluation records and receipts. |
| `runs/RUN_TAG/policy/curate/` | Observations and synthesis across experiments. |
| `runs/RUN_TAG/policy/events.jsonl`, `runs/RUN_TAG/policy/human_actions.jsonl` | Protocol transitions and human decisions, including nomination. |
| `runs/RUN_TAG/nodes/NODE_ID/` | Archived optimizer source and evaluator output. |

Analyze's `implementation_receipt` preserves the hashes, paths and line numbers
used to verify a change. Its `finding_summary` gives the result in the
dashboard. Trusted code summarizes the objective response for Analyze. For
older campaigns, `graph_policy.py backfill-brief` prepares requests from
existing evidence and `graph_policy.py backfill-apply` validates the responses.

## Viewing a campaign

```bash
# Live dashboard
python3 src/dashboard/server.py --run-tag "$RUN_TAG" --port 8765

# Static site for one campaign, or for all campaigns if --run-tag is omitted
python3 src/dashboard/export_site.py --out site --run-tag "$RUN_TAG"
python3 -m http.server --directory site
```

The static site includes the code tree, node provenance, findings and task
scores. Its inspector loads each node's details on demand. The live dashboard
also shows execution slots and run logs. Use `--inline` for a local single-file
data bundle or `--keep-logs` to retain bounded log tails in an export.

```bash
bash gitpush/publish_site.sh --dry-run
bash gitpush/publish_site.sh
```

The publisher uses a separate Pages checkout in `site/`. Once it exists,
successful round closes trigger publication. Set `SPIRAL_SITE_PUBLISH=0` to
disable automatic publication. For scheduled publication, the repository
includes a [Slurm scrontab](gitpush/publish_site.scrontab).

## Local development

```bash
python3 -m unittest discover -s tests -t . -v
python3 src/tool/sync_agents.py --check
```

When running the tests inside a Slurm allocation, clear both job variables so
the live GPU count does not change the test fixtures.

```bash
env -u SLURM_JOB_ID -u SLURM_JOBID python3 -m unittest discover -s tests -t .
```
