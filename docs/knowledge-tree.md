# The research knowledge tree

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
  Curate and no evidence-triggered historical review; the internal catalog is
  still built incrementally;
- each plan pins the tree sequence it read (`policy/knowledge/pins/`);
- Search Policy and idea see the outline and `tried_here`; improve, draft and
  debug see the cards their ticket targets. Reading is optional, beside web
  search; a position or intent that draws on the tree records `knowledge_basis`.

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
