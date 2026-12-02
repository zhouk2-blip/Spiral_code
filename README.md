# HACO Molecular Design

An evidence-driven search campaign whose product is a reliably high-scoring
molecular-optimization algorithm. Research agents choose the science; a
deterministic protocol keeps the experiments comparable, auditable, and
recoverable.

This `explore_exploit` branch contains the research framework, with no tracked
`runs/` data. Experiment archives stay on the server under
`runs/<RUN_TAG>/nodes/` and are never pushed anywhere; the only thing published
is the [static research site](#viewing-a-campaign), republished at every round close.
For catalog maintenance and persistent research, see
[research operations](docs/research-operations.md) and the
[SPIRAL2 semantic review](docs/SPIRAL2-catalog-review-2026-09-23.md).
Each campaign opens a hypothesis tree during Discovery. Roles follow its claims,
designs and conditional conclusions through to cataloged experiments. Use
`graph_policy.py hypotheses` to navigate, `research_catalog.py query` to find
experiments and `research_catalog.py locate` to inspect source, reports and
Search artifacts. See [campaign hypotheses and adoption](docs/hypothesis-tree.md).

The [project vision and research plan](docs/project-vision/README.md) connects
the design discussions, the current role contracts and the experiments still
needed to evaluate the research process.

`advance` dispatches each research role with a compact `task_spec`. Agents use
`graph_policy.py task-input` to read selected fields from their pinned request,
then follow the references to source code, experiments and hypothesis records.

The benchmark is five independent GuacaMol and PMO objectives. Each task allows
exactly 300 unique oracle calls, ten of which are fixed initial molecules. The
score of one evaluation is `val_score`, the equal-weight mean of the five final
Top-1 values. A node is ranked by the arithmetic mean of its seed-level scores.

## The campaign

New campaigns use `search_workflow: explore_exploit`. Set
`discovery_lineage_budget` to the number of distinct Idea/Draft roots. Every
root completes the same Search seed panel. After Curate closes the round,
Search Policy chooses one measured Parent across all lineages and assigns
one question per execution slot. Improve plans and evaluates the siblings
in parallel. Each Parent can be selected in `max_parent_rounds` registered
rounds (default 3). Reopening a plan resumes that same opportunity.

The Search Policy request contains the available Parents, their remaining
rounds and recent selections. The hypothesis tree records the decision and
links the sibling tickets to their claims and results. At a closed search
round a human can use `nominate_final_node` to freeze any measured optimizer
and run hidden confirmation. Exhausting the Parent pool opens the nomination gate.

### Staged campaigns

Existing staged runs and new runs explicitly using `search_workflow: staged`
follow the stages below.

```text
A. Discovery
   the screen
     16 Method Lineages on seed 0: Draft implements each Idea's complete design as its root
     Each root can carry a matched evaluation of the base paper's runnable released method
     Top 8 by absolute root score receive seeds 1 and 2
     Top 4 by three-seed mean are the finalists
   free improvement of the finalists
     no Blueprint and no Layer: each Child tests one algorithmic mechanism and its predicted decision change
     four siblings per wave, three seeds per Child, the Anchor selected after each wave
     at most 12 Children per finalist (discovery_improvement_budget)
                  |
   human gate: choose one lineage and record why
                  |
B. Research in Depth
   no Blueprint; the Search Policy arranges each experiment's Parent and change every round
   portfolio width follows the assigned GPUs
   explore at most 20 new research nodes per window, with agent-chosen width/depth
   close batches without Anchor selection; select once at the window boundary
   no lifetime research ceiling; only a human stops the stage
                  |
   human gate: stop deep research, then choose the one node to refine and record why
                  |
C. Finetune
   a Layer Blueprint decomposes the selected node and plans its refinement
   one active Layer at a time, four siblings per wave, three seeds per Child
   every refinement is a new Child on the selected node's branch; its record is untouched
   at most 24 Children (finetune_max_children); no method replacement, no new external model
                  |
   human gate: nominate the final node
                  |
D. Confirmation
   the nominated node on the hidden Confirmation Seeds; the campaign locks
```

One role, the Search Policy, holds both research decisions. Ordinarily it arranges
each experiment's Parent and change; at a prescribed boundary - the close of a
Discovery or Finetune wave, an ended exploration window - it is asked separately
to select the Anchor from the frozen Eligible Shortlist. The two are different
requests under different contracts, and the evaluation constraints behind the
shortlist stay the protocol's.



## Repository layout

```text
src/                     source code
  protocol/              research protocol: graph_policy.py CLI and policy_core/
  evaluator/             protected Evaluator: evaluate.py, prepare.py, the oracle-side contracts
  candidate/             Candidate environments, assets, snapshots and the wheelhouse
  dashboard/             live dashboard and the static site export
  tool/                  what the orchestrator and agents read: program.md, contract.md, shared agent rules,
                         role field rules (roles/), method catalogues; sync_agents.py projects
                         the agent prompts into .codex
data/                    GuacaMol / PMO benchmark and held-out tasks, the DRD2 oracle model
oracle                   link to data/oracle: the scoring library opens oracle/*.pkl from the repository root
  guacamol/              corpus written by src/evaluator/prepare.py (git-ignored)
server/                  MSI / Slurm: submission, bootstrap, slot lifecycle, held-out runs
gitpush/                 node_archive.py (inheritance and finalization on the server) and the site publisher
config/                  campaign settings and research settings
docs/                    operating notes, audits; docs/design/ holds the design-process record
schemas/ tests/ .claude/ .codex/
```

## Design documents

| File | What it governs |
| --- | --- |
| `docs/design/redesign.md` | Original redesign specification, including the historical Development stage. For current stages follow the campaign above and `src/tool/program.md`. |
| `docs/design/context.md` | The vocabulary companion to that specification. |
| `src/tool/contract.md` | The hard benchmark protocol and the `optimize.py` contract. |
| `src/tool/program.md` | The orchestrator loop that drives one campaign. |
| `.claude/agents/<role>.md` | Each research role's prompt, one readable page that states the whole job: its role and handoff, what it reads first, its task spec, the steps it takes, the JSON it returns, and what it never does. |
| `src/tool/roles/<role>.md` | The exact rules behind a refused answer, for the roles whose answers need them (improve, analyze, curate, search_policy). |
| `schemas/research_protocol.schema.json` | Every payload, in one versioned artifact. |
| `runs/RUN_TAG/policy/blueprints/` | The workflow decomposition and refinement plan of the node Finetune selected, produced by the `blueprint` role. There is no generic workflow document; the Blueprint replaces it. |
| `src/tool/smiles_method.md`, `src/tool/cross_domain_black_box_methods.md` | Method catalogues the Idea role mines. |

## Architecture

```text
src/protocol/graph_policy.py           CLI and the commands `advance` runs (`AdvancePort`)
src/protocol/policy_core/loop.py       `advance`: what happens next, read from saved state, and its result
src/protocol/policy_core/campaign.py   settings, stages, protocol, shortlist, human actions
src/protocol/policy_core/evidence.py   nodes, replicas, statistics, Curate ledger, dossiers
src/protocol/policy_core/agents.py     research-agent dispatch, contracts, validation
src/protocol/policy_core/execution.py  slots, replica queue, Slurm boundary, receipts
src/protocol/policy_core/molecules.py  the generated SMILES behind the scalar score
tests/                            one tree exercising the protocol through these modules
```

Research agents never guess where evidence lives. Every per-ticket role reads
one brief written by `graph_policy.py brief`, and the campaign-wide roles read
the request document that `advance` writes through `plan`, `close-round` and
`reselect-anchor`. The brief carries the
ticket, the frozen stage profile, the lineage's nodes with their three-seed
evidence, the active Layer, the Mechanism Clusters, resolved artifact paths, and
the exact context the protocol will validate the decision against.

## Two findings per node

`analyze` returns both accounts of one result. `implementation_receipt` is the
forensic trail of hashes, paths, and line numbers, kept as the audit record.
`finding_summary` is the human-readable finding the dashboard shows: a headline,
what changed, what happened, and what it means. Only the headline is
length-bound; the summary exists to be readable, not to be short.

No agent reads the generated molecules. Trusted code derives, per task, how far
the objective separated what the node produced, and Analyze receives it as
`context.objective_response`.

The Research Intent carries the matching half. Its `approach` states, before the
run, how the method this node builds on works and what this node does
differently. The dashboard shows it directly above the finding, which is why the
finding never restates the change.

A campaign recorded before these fields existed is completed in place:

```bash
python3 src/protocol/graph_policy.py backfill-brief --run-tag NAME
# answer each runs/NAME/policy/backfill/NODE.request.json
python3 src/protocol/graph_policy.py backfill-apply --run-tag NAME
```

The request carries only what the record already holds, and every answer meets
the same contracts the live roles face. A backfilled artifact re-presents
evidence; it never adds a claim the campaign did not earn, and it never touches
what an observation claims.

The evaluator side is separate and protected: everything in `src/evaluator/`
(`evaluate.py`, `evaluation_contract.py`, `candidate_execution.py`,
`prepared_artifact.py`, `candidate_bundle.py`, `prepare.py`). It owns the oracle, the seeds, the scoring, and result validation.
Candidate code receives only public protocol inputs and permitted feedback.

## Authority

| Who | Owns | Does not own |
| --- | --- | --- |
| Research Graph Protocol | provenance, comparable evaluation, stage gates, evidence rules, resource boundaries, deterministic eligibility | scientific hypotheses or a fixed exploration direction |
| Agent research roles | Search Policy: goals, hypotheses, the experiment portfolio and its Parents, the deep-research oracle feedback batch, ending a window, and, as a separate request, the formal Anchor within the frozen shortlist at each prescribed boundary; Blueprint: the Finetune decomposition; Curate: cross-experiment knowledge | scores, seeds, oracle budgets, stage gates, human-only actions, the order of work |
| Human Control | entry to deep research, one-round context (Round Injection), budgets, stopping deep research, the node Finetune refines, stopping Finetune, final nomination | rewriting completed evidence or a frozen round |

## Running a campaign

```bash
# 1. Inside a Slurm allocation, on branch explore_exploit with a clean tree.
bash server/bootstrap.sh run_tag=NAME settings=config/campaign_settings.example.json

# 2. Drive the loop as described in src/tool/program.md: do the work advance returns, then call it again.
python3 src/protocol/graph_policy.py status  --run-tag NAME
python3 src/protocol/graph_policy.py advance --run-tag NAME
```

Copy `config/campaign_settings.example.json` and set `research_question` to the scientific
question Discovery should investigate. It becomes the hypothesis tree's root and
appears in the Idea brief. The example asks how to improve molecular optimization
with at most 300 oracle calls per task.

Every value marked supplied or calibrated is a launch input: the
base task timeout, the prepare timeout, the node timeout grace, the Anchor
equivalence margin, the per-task regression margins, and the minimum mean effect
per stage. Bootstrap fails with the exact missing field name rather than
starting on a default.

The stage budgets are settings too. `discovery_finalist_count` is how many
screened lineages go on; `discovery_improvement_budget` and
`discovery_improvement_wave_size` are each finalist's free-improvement Children
and its wave (a budget of 0 sends the finalists straight to the human gate);
`finetune_max_children` and `finetune_wave_size` bound Finetune. A human may
change the two budgets at a settled round boundary with `adjust_budget`. The
`development_*` settings of the retired Development stage are refused for a new
campaign and kept, untouched, by a campaign that was frozen with them.

`slot_seed_concurrency` is optional. The example sets it to 3, so a slot runs a
ticket's three seeds at once inside its one resource lease; without it a slot
runs them one after another. The seeds share the slot's GPU, cores and memory.
Lower it for Candidates whose seeds do not fit in GPU memory together.

With `data/heldout_tasks.json` present, advance also evaluates each new Anchor of
Research in Depth on the held-out Objectives (eight seeds, every slot) before
it plans the next round. `python3 src/protocol/heldout_report.py --run-tag NAME`
shows how each Anchor transfers; no agent sees these results.

Inside Slurm, `init`, `plan`, and `advance` obtain the GPU count from the live
job's `AllocTRES` through `scontrol`. At each closed-round boundary they update
`assigned_gpu_ids`, `execution_slot_count`, the settings hash, and the slot pool
automatically. Two allocated GPUs give two slots and a two-position ordinary
Research-in-Depth round; four give four. There is no need to edit the campaign
JSON when changing allocations. `status` reports the last synchronized allocation.
The GPU ids are logical slot labels; `srun` assigns the actual devices.

An already frozen round, its recovery transactions, and completed evidence keep
their original settings and plan. If the allocation changes during that round,
the new width takes effect after it closes and its slots are finalized. A stale
job id, a non-running job, or an allocation with no GPUs is rejected at resource
synchronization. Without a Slurm job id, the saved GPU list remains the fallback
for offline planning and replay. No allocation is requested by these commands.

Adding GPUs changes execution concurrency and the next deep-research portfolio
capacity. It does not change Discovery quotas, the Discovery and Finetune wave
sizes, per-slot CPU/memory requirements, seed requirements, oracle budgets, or completed evidence.

## Viewing a campaign

```bash
# Live, read-only dashboard over runs/RUN_TAG/policy (polls every few seconds).
python3 src/dashboard/server.py --run-tag NAME --port 8765

# Static export of the research record, ready for GitHub Pages or a zip file.
python3 src/dashboard/export_site.py --out site                      # every campaign
python3 src/dashboard/export_site.py --out site --run-tag NAME --title "How SPIRAL found X"
python3 src/dashboard/export_site.py --out site --inline             # local file:// only
```

The export runs the same projections as the live server once and writes them as
JSON next to a copy of the frontend, so the two never diverge. It keeps the
discovery tree, the best lineage, each node's method and provenance, the finding,
and the five-task result. It strips the operations plane:
build slots, resource pools, events, integrity findings, run logs, and
implementation receipts (`--keep-logs` retains the bounded log tails). Like the
experiment archive, the record is split per node: `data/RUN_TAG/state.json` holds
only what draws and searches the tree, including each node's round, ticket and
exploration window, and `data/RUN_TAG/nodes/NODE.json` holds what the inspector shows,
loaded when that node is opened. The `site/` directory is git-ignored; publish
it from a separate repository, or serve it locally with
`python3 -m http.server --directory site`.

```bash
# Export, commit and push to the Pages repository (cloned into site/ on first use).
bash gitpush/publish_site.sh                 # takes the same options as export_site.py
bash gitpush/publish_site.sh --dry-run       # export and show the change, no commit

# Publish every day at 03:00 as a Slurm scrontab job (login-node crontab is disabled).
scrontab gitpush/publish_site.scrontab       # log: .scratch/publish_site.log
```

Once the `site/` checkout exists, every successful round close republishes the
site, so the page follows the campaign round by round. `advance` does not wait for it: it returns the publication under
`background` for the orchestrator to start while planning continues. The manual
`close-round` command runs it directly and reports `site_publication`. Output is
logged to `.scratch/publish_site.log`. A failed publish never fails the close.
`SPIRAL_SITE_PUBLISH=0` disables it. An export that only restamps `generated_at`
is discarded, so nothing commits unless the record moved; a commit whose push
failed is pushed on the next run. `--inline` is refused for publication: one
`site-data.js` outgrows GitHub's 100 MB file limit.
`SPIRAL_SITE_DIR`, `SPIRAL_SITE_REMOTE`, `SPIRAL_SITE_BRANCH` and `SPIRAL_SITE_TITLE`
override the checkout, the repository, the branch and the masthead title.

## Local development

```bash
python3 -m unittest discover -s tests -t . -v
python3 src/tool/sync_agents.py --check

# Inside a Slurm allocation, hide the job from the tests: the protocol reads the
# live allocation through either variable and would size the fixtures by it.
env -u SLURM_JOB_ID -u SLURM_JOBID python3 -m unittest discover -s tests -t .
```

The test tree needs no third-party package. Each `.claude/agents/<role>.md` is one
readable page with the same six sections: Role (with the handoff drawn), Read
first, Input, Do, Output and Never. Each prompt states its own job in full: the
task spec it is handed, the command that reads its request, a few numbered
steps, and the JSON it returns. No rule file is shared between roles. Only the
exact rules behind a refused answer live outside a prompt, in
`src/tool/roles/<role>.md`, named under "Read first". `sync_agents.py` projects the agent
files and `.claude/hooks/guard.py` into `.codex/`.

## Campaign artifacts

```text
runs/RUN_TAG/policy/settings.json          frozen, hashed campaign settings
runs/RUN_TAG/policy/snapshot.json          the campaign state machine
runs/RUN_TAG/policy/events.jsonl           append-only transition log
runs/RUN_TAG/policy/human_actions.jsonl    every human action in full, the audit record
runs/RUN_TAG/policy/nodes/                 Algorithm Nodes
runs/RUN_TAG/policy/replicas/              Evaluation Replicas with their receipts
runs/RUN_TAG/policy/curate/                immutable observations and Mechanism Clusters
runs/RUN_TAG/policy/blueprints/            Layer Blueprints, one file per version
runs/RUN_TAG/policy/plans/                 frozen work plans
runs/RUN_TAG/policy/shortlists/            Eligible Shortlists
runs/RUN_TAG/policy/dossiers/              read-only human-gate dossiers
runs/RUN_TAG/policy/reports/               round reports
runs/RUN_TAG/policy/backfill/              reader-facing artifacts added after a schema change
runs/RUN_TAG/nodes/NODE_ID/                published source, per-seed evaluator output
```

Every round report answers which nodes and replicas ran, which mechanisms
activated, which findings were Knowledge-only or refuted, which nodes reached the
shortlist, why the selector chose or rejected each candidate, which Curate
findings shaped the plan, which ablation ran, whether complexity rose or fell,
how a Round Injection was used, how slots were allocated, which oracle batch and
timeout profile applied, and what budget remains.

## External research and Candidate bundles

Research in Depth develops the selected lineage through successive tests of one
algorithmic mechanism at a time, guided by observed bottlenecks. Improve plans record applicable external literature before
binding. Each node owns an inheritable Candidate package with `external/` code,
registered offline model assets and its own resolved dependencies. Base versions
initialize roots; Children may replace or remove dependencies. See
[Candidate bundles](docs/candidate-bundles.md) and the
[2026-10-02 change record](docs/2026-10-02-research-freedom-and-candidate-bundles.md).
