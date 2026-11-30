# Historical research knowledge tree

> Archived design. Current campaigns use a [campaign-local hypothesis tree](hypothesis-tree.md).

This document describes pre-adoption campaigns. New campaigns use a campaign-local hypothesis tree. The adoption procedure preserves existing tree records and their revisions. [Campaign hypotheses and adoption](hypothesis-tree.md).

The knowledge tree is transferable research memory: the algorithmic and
structural mechanisms campaigns tried, and the insights their experiments taught,
in text that names no Objective and no experiment. It lives outside every run, so
several campaigns, and other scenarios, can share one tree. The design and its
decisions are in [the round-speed and knowledge-tree design](2026-11-05-round-speed-and-knowledge-tree.md).

## What is in it

```text
knowledge/<tree>/
  scenarios/<scenario_id>.json   one per setting; a changed setting is a new scenario
  patches/<seq>-<patch_id>.json  append-only; the tree is their fold
  tree.json                      the current fold, rebuilt from patches at will
  cards/<node_id>.md             one readable card per active node
```

Roots are families. Below them Curate decides the levels: which node is a specific
mechanism, when an intermediate node, a merge or a move is due. A node carries
`name`, `principle`, `situations` (the research situations it addresses),
`recipe` (the best known structural realization) and `related` links. An insight
carries its `statement`, `polarity`, the `situation` and `conditions` it held in,
its `scenario` and its `support` (campaign, round, experiment IDs). Trusted code
checks structure only: IDs, parents, cycles, merges, registered scenarios, and no
Objective name or experiment ID in transferable text. Nothing hashes source files.

The directory is ignored on `agent/root`; publish it from its own repository or
branch (for example `git -C knowledge/<tree> init` and push to a `knowledge`
branch). One file per patch means concurrent campaigns never edit the same file.

## Joining a campaign

```bash
python3 src/protocol/knowledge_tree.py enable --run-tag RUN_TAG --tree knowledge/<tree> \
    --scenario scenario.json [--no-read-foreign] [--read-only]
```

`scenario.json` holds `scenario_id`, `domain`, `summary`, `objective` and
`prior_data`; budget, resources and metric are filled from the frozen campaign
settings. Campaigns with the same setting share a `scenario_id`. The command
registers the scenario and writes `runs/RUN_TAG/policy/knowledge/settings.json`.
From the next round on:

- every recorded improve, ablation or draft node gets one node-mode Curate
  request, issued while other slots run; Curate records its insight in the tree or
  skips it with a reason;
- the round closes only after all of them were curated, with no round-level
  Curate and no evidence-triggered historical review; the catalog is still built
  incrementally, as the campaign's background experiment index;
- each plan pins the tree sequence it read (`policy/knowledge/pins/`);
- Search Policy and idea see the outline and `tried_here`; improve, draft and
  debug see the cards their ticket targets. The tree is what they read first; web
  search stays beside it, and a position or intent that draws on the tree records
  `knowledge_basis`. In a tree campaign a position's `mechanism_ids` are tree node
  IDs, taken from `knowledge_basis.node_ids` when left out.

## The tree first, the catalog on demand

The tree and the catalog do different jobs, and a research role uses them in a
fixed order.

| | Knowledge tree | Catalog |
| --- | --- | --- |
| Holds | mechanisms, insights, counterexamples | every recorded experiment of one campaign |
| Maintained by | Curate, the only classifier and the only writer | trusted code, at each round close |
| Answers | what was learned, in which situation, under which conditions | what was run, on which Parent, under which profile, with what result, and where its evidence is |
| Reaches a request as | `context.knowledge`: outline or cards, `tried_here`, the read and `trace` commands | `context.catalog`: the pinned version and the `query` and `locate` commands, nothing inlined |

1. **Read the tree.** Mechanisms, insights and counterexamples, with their
   situations and conditions.
2. **Trace a support.** An insight's `support` names its campaign, round and
   experiment node IDs. `locate` returns that experiment's Research Intent, source,
   per-seed results, Analyze report and logs:

   ```bash
   python3 src/protocol/research_catalog.py --run-tag CAMPAIGN locate NODE_ID
   ```

   It reads the experiment's ledger record and needs no catalog, so a support from
   another campaign on the same server resolves with that campaign as `--run-tag`.
   Only Search Seeds are located.
3. **Query the catalog when the tree is not enough**: the full history,
   experiments the tree does not hold, or whether a change was already tried.

   ```bash
   python3 src/protocol/research_catalog.py --run-tag RUN_TAG query --parent NODE        # tried on this Parent
   python3 src/protocol/research_catalog.py --run-tag RUN_TAG query --not-in-tree        # not held by the tree
   python3 src/protocol/research_catalog.py --run-tag RUN_TAG query --tree-node ID       # sitting at or below a tree node
   python3 src/protocol/research_catalog.py --run-tag RUN_TAG query --text "words" --rounds 40-60 --result refuted
   ```

   Other filters are `--node`, `--lineage`, `--stage`, `--direction`,
   `--mechanism` (a tree node, a catalog identity or a registered signature),
   `--version` (the round's pinned catalog) and `--limit`. Each row is one
   experiment: Parent, round, direction, mechanism, conditions, evaluation
   profile, result, score against its Parent, the status of each evidence layer,
   the tree nodes it sits under (`knowledge_nodes`) and the insights that cite it
   as support (`insights`). The tree holds an experiment only when an insight cites
   it; `--not-in-tree` lists the ones none does. With `--text`, any shared word matches and rows
   are ranked by how many they share. A row locates and describes; whether two
   experiments are the same attempt is the reader's judgement.

4. **Search the literature** when campaign knowledge still falls short, and
   **record what was adopted in `knowledge_basis`**: `node_ids` and `insight_ids`
   (at least one of them), `how_used`, and optionally `experiment_node_ids` (the
   experiments traced or found in the catalog; each is one this campaign recorded
   or one a live insight cites) and `literature` (`title`, `url`, `finding`,
   `applicability`).

Both commands only read, and each step reads only what the question needs. Role
visibility is unchanged. In a campaign that anonymizes its Objectives a design
role's request names the commands with `--view labelled`, so it gets labels and
views instead of raw files whichever campaign it traces into; Analyze and the
other roles that read real names pass `--view real`. Only Search Seeds are ever
located: confirmation and held-out evidence are not reachable through either. A campaign that is not joined to a tree keeps the catalog inline in
its requests, as before.

Another campaign's insight is a prior to adapt, never this campaign's evidence.
`--no-read-foreign` hides other campaigns' insights; `--read-only` lets a campaign
read but never write.

## Reading

```bash
python3 src/protocol/knowledge_tree.py outline --tree knowledge/<tree> [--seq N]
python3 src/protocol/knowledge_tree.py show NODE --tree knowledge/<tree> [--seq N]
python3 src/protocol/knowledge_tree.py search "late proposals collapse onto few scaffolds" --tree knowledge/<tree>
```

## Migrating a catalog

A campaign that already has a catalog moves it in one family at a time, at a
settled round boundary:

1. `register-scenario` (or `enable`) the scenario in the tree.
2. `migrate-prepare --run-tag RUN_TAG --scenario-id ID --out DIR` writes one
   Curate migration request per active family. Answer each request (Curate
   migration mode) into `DIR/responses/`.
3. `migrate-report --out DIR` writes `DIR/screening.md`: every mechanism kept or
   removed, with its reason. A human reviews it.
4. `migrate-apply --run-tag RUN_TAG --out DIR --tree knowledge/<tree>` appends the
   families and writes `policy/knowledge/aliases.json`, where removed and retired
   identities resolve, so the campaign's old references keep working.
5. `enable` the campaign.
