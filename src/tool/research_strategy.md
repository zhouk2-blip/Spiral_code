# Designing a research experiment

Start with the source paper, reference implementation, actual Parent code and its
execution evidence. Trace a single observation through representation, decision,
evaluation and the next update. Write down the central mathematics and check what
the program actually computes, including normalization, conditioning, feedback
delay and the information available at each decision.

Work through a small numerical case. Compare intermediate values, orders or
probabilities on real Search traces where available. Identify the first decision
that would differ. If the mechanism activates but the final decision stays the
same, explain where its effect disappears. Before a first implementation use a
labelled illustrative calculation and identify the missing measurement.

State the conditions and uncertain assumptions behind the claim. Construct a
failure case and compare materially different explanations or architectures.
Give the source and candidate core pseudocode or architecture side by side in
`design_comparison`. Identify the changed computation, learning rule or feedback
path, the capability it introduces, and why the task's budget makes it valuable.
An intervention may redesign several interacting parts. Assess its depth by the
change in decisions. Code length, naming, radius, pool size, threshold, search
depth and terminal-batch adjustments provide no evidence of architectural depth.

Register a prediction, a differentiating observation, a falsifier and the
conditions of interpretation. Explain which subsequent design each outcome
would justify. An informative performance loss can motivate another experiment
when evidence identifies a concrete obstacle and a different design to test.
Keep explicit the distinction between a score, implementation failure,
mechanism activation and support for the broader conditional principle.

Keep experiment conclusions in hypothesis records. Curate may propose a
versioned strategy principle with evidence, scope and uncertainty. The proposal
is advisory. The frozen benchmark, evaluation policies and role permissions
remain under protocol control.
