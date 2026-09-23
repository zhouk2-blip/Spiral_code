# Versioned experimental research

The experiment ledger is the record of what ran. A catalog is a revisable,
source-addressed interpretation, not a replacement ledger. An Algorithm Node
still has one code Parent; a research explanation may cite many sources.

## Objects

- A Research Goal is either a scientific question or a performance objective.
  Its criteria, scope, origin, revisions, obstacles and expenditure persist.
  A counterexample can answer a question without achieving a performance goal.
- An Approach is a route to a goal. Alternatives, prerequisite questions and
  combinations cite their dependencies and explain which obstacle they resolve.
  Completing a dependency never completes its parent automatically.
- An Algorithm Node is one executable implementation, its code Parent and its
  evaluated conditions. Replicas are its individual seed evaluations; node count,
  complete evaluation count, complete Parent-pair count and promotion count differ.
- A Specific Mechanism has an opaque stable ID, a principle, conditions and
  implementation variants. Names and signatures are aliases, not identity tests.
- A Family groups mechanisms by a question or principle. Classification can
  change; historical cluster references resolve through versioned many-to-many
  mappings. An unreviewed node remains searchable without a guessed identity.
  Research questions form the navigation above families. Active identities and
  retired objects have separate counts; merging an object preserves its aliases,
  source decisions and earlier versions. A code comparison can justify a shared
  principle with distinct implementation variants without asserting equivalent
  experimental outcomes.
- An Evidence Interpretation separates execution, direct behavior, downstream
  behavior, score and contribution. Each claim records prediction, observation,
  baseline, provenance and uncertainty. Missing measurement, undecidable
  measurement and counterexample are different states. Original verdicts remain.

## Persistence and boundaries

Catalog versions are content-addressed complete releases. The current pointer
changes atomically only at a safe boundary. Each plan pins its version; tickets
keep that pin after subsequent publication or rollback. Source manifests detect
changed inputs. Reviews use the existing file request/response seam without
claiming an execution slot. Raw observations and old clusters are never rewritten
by catalog operations. New Curate interpretations and handoffs live separately.

Research state has immutable revisions and an atomic current pointer. Admission
reserves expenditure before dispatch, recording the ticket identity so retries
cannot double-charge. All goals and prerequisite routes share the selected
lineage's lifetime account: renaming or subdividing cannot reset expenditure.
Criteria revisions reopen the goal; answering a revised question does not satisfy
the original criteria. A performance completion needs matching recorded scores.
Contribution criteria identify the target mechanisms and whether they concern an
individual component or the joint intervention. Joint evidence does not answer a
component criterion. Learning progress is deduplicated by source and scientific
content; a new Parent panel or changed interpretation can add knowledge, while
renaming a catalog entry or regrouping the same findings cannot reset stagnation.

Contribution evidence is conditional on the intervention, mechanism identities,
composition, evaluation profile and paired seeds. A removal can support positive,
negligible or negative contribution. Incomplete panels remain unresolved.
Changing a Parent ID alone is not evidence of a changed condition, and matching
names alone is not evidence of the same composition.

Processing coverage is independent of scientific support. `unread` and
`needs_recheck` are unfinished maintenance; `inspected_unresolved` records what
was read and which evidence or experiment is missing; `interpreted` means a
sourced explanation exists, including negative or mixed conclusions. A completed
review workflow can leave historical coverage unfinished. New node evidence
reopens affected mechanism and family summaries. Unknown Anchor composition is
an explicit composition review task, never an empty contribution checklist.

New identities enter through an explicit search decision against the frozen
catalog: reuse, variant, new mechanism within a family, or new family with a
boundary justification. Semantic similarity is a retrieval cue only. A required
prerequisite specifies acceptable outcomes of a registered criterion; an answered
counterexample cannot satisfy a route that needs positive activation. Reference
edges do not block admission. Revised evidence invalidates a previously accepted
prerequisite until its outcome is assessed again.

Round closure has a durable transaction before committing the final campaign
state. A retry finishes reporting, research accounting and catalog ingestion
without repeating the Anchor decision or advancing the round. Planning recovers
this work before replacing tickets. Incremental ingestion receipts preserve later
semantic reviews, and a recorded publication phase lets review resume after
CURRENT changed but before its completion marker was saved. Curate and Anchor
Selector read the same round pin as its tickets; terminal tickets alone do not
permit publication while their round still awaits closure.

## Context and verification seams

Inline the task, original intent, compact Parent evidence, relevant mechanisms,
counterexamples and current research state. Disclose long audits and unrelated
history through typed paths and pinned versions. Validation recognizes the full
authorized evidence index even when the corresponding records are not inline.
Pending sibling intents are visible before a second equivalent trial is bound.

Public tests exercise catalog build/validate/publish/rollback, research
update/admission/recovery, and planning/binding/round closure in temporary
campaigns. Production replay only reads the old run and writes new catalog
artifacts. It never evaluates, selects a lineage or changes campaign stage.

The organizational reference is [Prove2me missions and milestones](https://github.com/prove2me/prove2me_workspace/blob/main/references/missions.md):
persistent objectives, reusable subresults and revision history are useful here.
Experimental evidence does not inherit its automatic proof-completion cascade.
