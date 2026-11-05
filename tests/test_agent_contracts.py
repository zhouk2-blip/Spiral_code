"""Agent contracts: valid fixtures, invented evidence, and authority overreach."""
from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path
from typing import Any, Sequence

from scripts.policy_core import ProtocolError, agents, campaign, contexts, literature, validate_payload, write_json
from scripts.policy_core.agents import AgentContractError, PendingAgentDecision
from tests import fixtures


class DispatchTest(unittest.TestCase):
    def test_every_role_maps_to_a_schema_payload(self) -> None:
        from scripts.policy_core import payload_kinds

        known = set(payload_kinds())
        for role, kind in agents.ROLE_PAYLOADS.items():
            self.assertIn(kind, known, f"role {role} has no schema payload")

    def test_a_missing_decision_is_pending_not_invalid(self) -> None:
        with self.assertRaises(PendingAgentDecision):
            agents.request("curate", agents.context_for("curate"), agents.FakeAdapter())

    def test_an_unknown_role_is_refused(self) -> None:
        with self.assertRaises(AgentContractError):
            agents.request("promote", {}, agents.FakeAdapter())


class ResearchIntentContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.context = agents.context_for(
            "improve",
            evidence_view={"nodes": {"n-000000000001": {}}, "clusters": {}},
            suggestion_batch_size=10,
            minimum_mean_effect=0.001,
        )

    def test_a_production_shaped_intent_validates(self) -> None:
        payload = agents.validate("improve", fixtures.intent(), self.context)
        self.assertEqual(payload["oracle_suggestion_batch_size"], 10)

    def test_a_score_only_intent_is_refused(self) -> None:
        broken = fixtures.intent()
        broken["mechanism"] = "raise"
        with self.assertRaises(ProtocolError):
            agents.validate("improve", broken, self.context)

    def test_invented_evidence_is_refused(self) -> None:
        with self.assertRaises(AgentContractError) as raised:
            agents.validate(
                "improve",
                fixtures.intent(used_evidence_node_ids=["n-ffffffffffff"]),
                self.context,
            )
        self.assertIn("unknown evidence", str(raised.exception))

    def test_an_agent_may_not_change_the_frozen_oracle_batch(self) -> None:
        with self.assertRaises(AgentContractError) as raised:
            agents.validate("improve", fixtures.intent(batch_size=5), self.context)
        self.assertIn("frozen stage profile", str(raised.exception))

    def test_an_agent_may_not_lower_the_calibrated_minimum_effect(self) -> None:
        with self.assertRaises(AgentContractError) as raised:
            agents.validate("improve", fixtures.intent(minimum_effect=0.00001), self.context)
        self.assertIn("noise calibration", str(raised.exception))

    def test_revisiting_a_cluster_requires_a_rationale(self) -> None:
        context = agents.context_for(
            "improve",
            evidence_view={"nodes": {}, "clusters": {"c-0123456789": {}}},
            suggestion_batch_size=10,
            minimum_mean_effect=0.001,
        )
        with self.assertRaises(AgentContractError):
            agents.validate(
                "improve", fixtures.intent(revisited_cluster="c-0123456789"), context
            )

    def test_a_silent_multi_layer_change_is_refused(self) -> None:
        context = agents.context_for(
            "improve",
            suggestion_batch_size=10,
            minimum_mean_effect=0.001,
            blueprint=fixtures.blueprint("L01"),
            active_layer="acquisition",
        )
        with self.assertRaises(AgentContractError) as raised:
            agents.validate(
                "improve", fixtures.intent(observables=("generator_entropy",)), context
            )
        self.assertIn("Blueprint revision or the Integration Layer", str(raised.exception))

    def test_a_bundle_of_unrelated_mechanisms_is_refused(self) -> None:
        """Two observables from two Layers is two experiments, not one Child."""
        context = agents.context_for(
            "improve",
            suggestion_batch_size=10,
            minimum_mean_effect=0.001,
            blueprint=fixtures.blueprint("L01"),
            active_layer="acquisition",
        )
        bundled = fixtures.intent(observables=("acquisition_entropy", "generator_entropy"))
        with self.assertRaises(AgentContractError) as raised:
            agents.validate("improve", bundled, context)
        self.assertIn("belongs to layer generator", str(raised.exception))

    def test_an_observable_inside_the_active_layer_is_accepted(self) -> None:
        context = agents.context_for(
            "improve",
            suggestion_batch_size=10,
            minimum_mean_effect=0.001,
            blueprint=fixtures.blueprint("L01"),
            active_layer="acquisition",
        )
        agents.validate("improve", fixtures.intent(observables=("acquisition_entropy",)), context)


class ResearchFreedomContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.parent = "n-000000000001"
        self.context = agents.context_for(
            "improve", stage="research_in_depth", require_literature_review=True,
            comparison_parent_id=self.parent,
            evidence_view={"nodes": {self.parent: {"literature_review": fixtures.intent()["literature_review"]}}},
        )

    def replacement(self):
        return fixtures.intent(
            used_evidence_node_ids=[self.parent],
            mechanism_signature="new representation and optimizer",
            method_change={"scope": "method_replacement", "previous_method": "Gaussian-process optimization",
                           "proposed_method": "external-model acquisition with local adaptation",
                           "rationale": "Parent uncertainty collapses; replace the method as one joint intervention."},
        )

    def test_new_depth_improvement_requires_a_recorded_review(self) -> None:
        payload = fixtures.intent()
        del payload["literature_review"]
        with self.assertRaisesRegex(AgentContractError, "requires a literature_review"):
            agents.validate("improve", payload, self.context)

    def test_a_signature_may_use_ordinary_conjunctions(self) -> None:
        # One coherent mechanism is a planning rule, not a word filter on its name.
        agents.validate("improve", fixtures.intent(
            mechanism_signature="exploration and exploitation balance, stall-gated"), self.context)

    def test_search_requires_queries_but_can_honestly_find_no_sources(self) -> None:
        agents.validate("improve", fixtures.intent(), self.context)
        payload = fixtures.intent()
        payload["literature_review"]["queries"] = []
        with self.assertRaisesRegex(AgentContractError, "actual queries"):
            agents.validate("improve", payload, self.context)

    def test_reuse_requires_known_nodes_with_recorded_reviews(self) -> None:
        payload = fixtures.intent()
        payload["literature_review"].update(status="reused", queries=[], source_node_ids=[self.parent])
        agents.validate("improve", payload, self.context)
        self.context["evidence_view"]["nodes"][self.parent] = {}
        with self.assertRaisesRegex(AgentContractError, "no recorded literature review"):
            agents.validate("improve", payload, self.context)

    def test_depth_allows_coordinated_method_replacement(self) -> None:
        agents.validate("improve", self.replacement(), self.context)

    def test_development_retains_its_method_scope(self) -> None:
        self.context.update(stage="development", require_literature_review=False)
        with self.assertRaisesRegex(AgentContractError, "only in Research in Depth"):
            agents.validate("improve", self.replacement(), self.context)

    def test_method_replacement_cites_its_actual_code_parent(self) -> None:
        payload = self.replacement()
        payload["used_evidence_node_ids"] = []
        with self.assertRaisesRegex(AgentContractError, "actual code Parent"):
            agents.validate("improve", payload, self.context)

    def test_recovery_and_ablation_do_not_replace_the_method(self) -> None:
        self.context['role'] = 'debug'
        with self.assertRaises(AgentContractError):
            agents.validate('debug', self.replacement(), self.context)
        self.context.update(role='improve', allow_method_replacement=False)
        with self.assertRaises(AgentContractError):
            agents.validate('improve', self.replacement(), self.context)


class LiteratureContractTest(unittest.TestCase):
    def setUp(self):
        self.parent = 'n-000000000001'
        self.context = agents.context_for('improve', stage='research_in_depth',
            evidence_view={'nodes': {self.parent: {}}}, comparison_parent_id=self.parent,
            allow_method_replacement=True)

    def test_review_is_optional_without_a_trigger_and_checked_when_present(self):
        payload = fixtures.intent()
        payload.pop('literature_review')
        agents.validate('improve', payload, self.context)
        payload['literature_review'] = fixtures.literature_review()
        payload['literature_review'].pop('basis')
        with self.assertRaisesRegex(ProtocolError, 'basis and adoptions'):
            agents.validate('improve', payload, self.context)

    def test_every_trigger_requires_review(self):
        triggers = [({'literature_basis': {'review_ref': 'review-fixture', 'method': 'converged proposals'}}, {}),
            ({'new_assets': ['checkpoint-hash']}, {}), ({'new_dependencies': ['model-lib==1']}, {}),
            ({}, {'new_assets': ['checkpoint']}), ({}, {'new_dependencies': ['model-lib==1']}),
            ({}, {'method_change': {'scope': 'component', 'previous_method': 'bounded iteration',
                'proposed_method': 'converged iteration', 'rationale': 'The primary source supports convergence as the missing element.'}})]
        for extra_context, extra_intent in triggers:
            with self.subTest(trigger=(extra_context, extra_intent)):
                payload = fixtures.intent(**extra_intent)
                payload.pop('literature_review')
                with self.assertRaisesRegex(ProtocolError, 'requires a literature_review'):
                    agents.validate('improve', payload, {**self.context, **extra_context})

    def test_scheduled_review_alone_does_not_force_literature(self):
        self.context['research_state'] = {'review_due': ['scheduled progress review']}
        payload = fixtures.intent()
        payload.pop('literature_review')
        agents.validate('improve', payload, self.context)

    def test_stagnation_and_blockers_recommend_but_do_not_force_literature(self):
        for state in ({'review_due': [literature.STAGNATION_REASON]},
                      {'blocker': 'The route cannot answer its registered question.'}):
            with self.subTest(state=state):
                payload = fixtures.intent()
                payload.pop('literature_review')
                agents.validate('improve', payload, {**self.context, 'research_state': state})

    def test_basis_rules_and_matching_source_urls(self):
        payload = fixtures.intent(literature_review=fixtures.literature_review())
        agents.validate('improve', payload, self.context)
        for basis in ('literature', 'mixed'):
            broken = copy.deepcopy(payload)
            broken['literature_review'].update(basis=basis, adoptions=[])
            with self.assertRaisesRegex(ProtocolError, 'at least one adoption'):
                agents.validate('improve', broken, self.context)
        broken = copy.deepcopy(payload)
        broken['literature_review']['adoptions'][0]['source_url'] = 'https://example.org/unlisted'
        with self.assertRaisesRegex(ProtocolError, 'match.*source URL'):
            agents.validate('improve', broken, self.context)
        broken = copy.deepcopy(payload)
        broken['literature_review']['basis'] = 'internal_evidence'
        with self.assertRaisesRegex(ProtocolError, 'empty adoptions'):
            agents.validate('improve', broken, self.context)
        broken['literature_review']['adoptions'] = []
        with self.assertRaisesRegex(ProtocolError, 'internal_evidence_reason'):
            agents.validate('improve', broken, self.context)

    def test_reuse_accepts_frozen_search_policy_review_id_or_path(self):
        review = fixtures.bottleneck_review(self.parent)
        self.context['search_policy_review'] = review
        payload = fixtures.intent(literature_review=fixtures.literature_review())
        payload['literature_review'].update(status='reused', queries=[])
        payload['literature_review']['source_review_refs'] = [review['review_id']]
        with self.assertRaisesRegex(ProtocolError, 'applicability'):
            agents.validate('improve', payload, self.context)
        payload['literature_review']['adoptions'][0]['applicability'] = (
            'The current Parent shows the same unconverged proposals this source addresses.')
        for reference in (review['review_id'], review['path']):
            payload['literature_review']['source_review_refs'] = [reference]
            agents.validate('improve', payload, self.context)
        payload['literature_review']['source_review_refs'] = ['invented-review']
        with self.assertRaisesRegex(ProtocolError, 'unknown search policy review'):
            agents.validate('improve', payload, self.context)

    def policy(self):
        policy = fixtures.Campaign.depth_policy(None, self.parent)
        policy['bottleneck_review'] = fixtures.bottleneck_review(self.parent)
        policy['portfolio'][0]['literature_basis'] = {'review_ref': 'review-fixture', 'method': 'converged proposals'}
        return policy

    def test_a_supplied_planning_review_is_checked_but_stagnation_does_not_demand_one(self):
        context = {**self.context, 'role': 'search_policy',
            'research_state': {'review_due': [literature.STAGNATION_REASON]}}
        policy = self.policy()
        agents.validate('search_policy', policy, context)
        plain = fixtures.Campaign.depth_policy(None, self.parent)
        agents.validate('search_policy', plain, {**context, 'bottleneck_review_recommended': True})
        for mutation in ('missing', 'unknown_node', 'unmatched_source', 'unknown_position', 'missing_basis'):
            broken = copy.deepcopy(policy)
            if mutation == 'missing':
                broken.pop('bottleneck_review')
            elif mutation == 'unknown_node':
                broken['bottleneck_review']['observed_bottleneck']['evidence_node_ids'] = ['n-ffffffffffff']
            elif mutation == 'unmatched_source':
                broken['bottleneck_review']['candidate_methods'][0]['source_urls'] = ['https://example.org/unknown']
            elif mutation == 'unknown_position':
                broken['bottleneck_review']['candidate_methods'][0]['portfolio_positions'] = [99]
            else:
                broken['portfolio'][0].pop('literature_basis')
            with self.subTest(mutation=mutation), self.assertRaises(ProtocolError):
                agents.validate('search_policy', broken, context)

    def test_continuation_is_frozen_and_legacy_follow_up_fields_remain_readable(self):
        from tests.test_exploration_windows import ExplorationWindowTest
        continuation = ExplorationWindowTest.continuation(self, self.parent)
        self.context['continuation'] = continuation
        payload = fixtures.intent(used_evidence_node_ids=[self.parent], continuation=continuation)
        agents.validate('improve', payload, self.context)
        payload['continuation'] = dict(continuation, change='An unregistered different mechanism change.')
        with self.assertRaisesRegex(ProtocolError, 'frozen continuation'):
            agents.validate('improve', payload, self.context)

    def test_a_continuation_copied_through_objective_labels_is_the_frozen_one(self):
        from tests.test_exploration_windows import ExplorationWindowTest
        continuation = ExplorationWindowTest.continuation(self, self.parent)
        continuation['interpretation'] = 'The mechanism activated but deco_hop proposals remained correlated.'
        self.context.update(continuation=continuation, evaluation_conditions={'task_ids': list(fixtures.TASKS)})
        copied = dict(continuation, interpretation='The mechanism activated but objective-B proposals remained correlated.')
        agents.validate('improve', fixtures.intent(used_evidence_node_ids=[self.parent], continuation=copied), self.context)
        swapped = dict(continuation, interpretation='The mechanism activated but objective-A proposals remained correlated.')
        with self.assertRaisesRegex(ProtocolError, 'frozen continuation'):
            agents.validate('improve', fixtures.intent(used_evidence_node_ids=[self.parent], continuation=swapped), self.context)

    def test_a_registered_different_mechanism_is_not_the_parents_renamed(self):
        from tests.test_exploration_windows import ExplorationWindowTest
        continuation = ExplorationWindowTest.continuation(self, self.parent, 'different_mechanism')
        payload = fixtures.intent(used_evidence_node_ids=[self.parent], continuation=continuation)
        self.context.update(continuation=continuation,
                            parent_intent={'mechanism_signature': payload['mechanism_signature'].upper() + '.'})
        with self.assertRaisesRegex(ProtocolError, "repeats its Parent's mechanism_signature"):
            agents.validate('improve', payload, self.context)
        # An obstacle intervention may keep the mechanism it repairs.
        continuation['mechanism_change']['relation'] = 'obstacle_intervention'
        payload['continuation'] = continuation
        agents.validate('improve', payload, self.context)
        self.context['parent_intent'] = {'mechanism_signature': 'temperature-scaled independent proposals'}
        continuation['mechanism_change']['relation'] = 'different_mechanism'
        payload['continuation'] = continuation
        agents.validate('improve', payload, self.context)

    def test_old_records_remain_schema_valid_and_summaries_preserve_adoptions(self):
        intent = fixtures.intent()
        for key in ('basis', 'adoptions', 'internal_evidence_reason'):
            intent['literature_review'].pop(key)
        node = {'node_id': self.parent, 'parent_id': None, 'lineage_id': 'L01',
                'stage': 'research_in_depth', 'code_hash': 'a' * 64, 'research_intent': intent}
        validate_payload('algorithm_node', node)
        node['research_intent']['literature_review'] = fixtures.literature_review()
        self.assertEqual(contexts.node_summary(node)['literature_review'], fixtures.literature_review())

    def test_a_node_summary_shows_every_observable_and_what_analyze_measured(self):
        observables = [{'name': f'observable-{index}', 'expected_direction': 'increase'} for index in range(9)]
        measured = [{'name': f'observable-{index}', 'observed_direction': 'increase', 'value': 'x' * 900,
                     'parent_value': 'baseline', 'source': 'policy/responses/analyze.json'} for index in range(9)]
        node = {'node_id': self.parent, 'research_intent': {'activation_observables': observables},
                'activation_evidence': {'observable_measurements': measured}}
        summary = contexts.node_summary(node)
        self.assertEqual(len(summary['research_intent']['activation_observables']), 9)
        rows = summary['activation_evidence']['observable_measurements']
        self.assertEqual([row['name'] for row in rows], [o['name'] for o in observables])
        self.assertEqual(set(rows[0]), {'name', 'observed_direction', 'value', 'parent_value'})
        self.assertLess(len(rows[0]['value']), 900, 'long values are excerpted')


class AnalysisContractTest(unittest.TestCase):
    def test_analysis_must_measure_every_pre_registered_observable(self) -> None:
        context = agents.context_for("analyze", research_intent=fixtures.intent(observables=("a", "b")))
        with self.assertRaises(AgentContractError) as raised:
            agents.validate("analyze", fixtures.analysis("n-000000000001", observables=("a",)), context)
        self.assertIn("pre-registered activation observables", str(raised.exception))

    def test_analysis_carries_no_eligibility_field(self) -> None:
        payload = agents.validate("analyze", fixtures.analysis("n-000000000001"), {})
        self.assertNotIn("anchor_eligibility", payload)

    def _layered(self, node_id: str, targets: Sequence[str]) -> dict[str, Any]:
        report = fixtures.analysis(node_id)
        report["evidence_interpretation"] = {
            "claims": {layer: {"status": "undetermined", "prediction": "Fixture prediction.",
                               "observed": "Synthetic fixture output.", "baseline_type": "code_parent",
                               "sources": [f"policy/nodes/{node_id}.json"], "reason": "Exercise the contract only."}
                       for layer in ("execution", "direct_behavior", "downstream_behavior", "score", "contribution")},
            "falsifier_layers": ["direct_behavior"], "interpretation_status": "needs_review",
            "contribution": {"conclusion": "unresolved", "target_mechanism_ids": list(targets),
                             "reason": "Exercise the contract only."},
        }
        return report

    def _catalog_context(self, node_id: str) -> dict[str, Any]:
        return agents.context_for(
            "analyze", node_id=node_id, require_layered_evidence=True,
            research_intent={**fixtures.intent(), "mechanism_signature": "regime_split_posterior",
                             "mechanism_ids": ["m-000000000003"]},
            catalog={"mechanisms": [{"mechanism_id": "m-000000000005"}]})

    def test_a_contribution_target_the_request_does_not_name_is_refused(self) -> None:
        """Free text, or an id the catalog may never mint, resolves to nothing at the close."""
        node_id = "n-1c27fae8e61d"
        # The node-suffix id looks right but nothing mints it: this intent reuses m-000000000003.
        for target in ("regime mixture of Gaussian processes", "m-1c27fae8e61d"):
            with self.subTest(target=target):
                with self.assertRaises(AgentContractError) as raised:
                    agents.validate("analyze", self._layered(node_id, [target]),
                                    self._catalog_context(node_id))
                message = str(raised.exception)
                self.assertIn("not a mechanism identity this request names", message)
                self.assertIn("regime_split_posterior", message)

    def test_a_contribution_target_takes_an_intent_id_a_catalog_id_or_the_signature(self) -> None:
        node_id = "n-1c27fae8e61d"
        for targets in (["m-000000000003"], ["m-000000000005"], ["regime_split_posterior"],
                        ["m-000000000003", "m-000000000005"]):
            with self.subTest(targets=targets):
                payload = agents.validate("analyze", self._layered(node_id, targets),
                                          self._catalog_context(node_id))
                self.assertEqual(payload["evidence_interpretation"]["contribution"]["target_mechanism_ids"], targets)


class CitedSourceContractTest(unittest.TestCase):
    """A citation is evidence: a file inside the run, refused where its role can still fix it.

    ``CatalogStore.build`` applies the same rule, but only once a round close has
    frozen the answer. One directory in one Curate review was enough to leave a
    finished round unclosable, so the rule is checked when the citation is bound.
    """

    def setUp(self) -> None:
        handle = tempfile.TemporaryDirectory(prefix="haco-sources-")
        self.addCleanup(handle.cleanup)
        self.run = Path(handle.name)
        self.node_id, self.parent_id = "n-c4c934fd6a68", "n-61b9b3bfb40d"
        (self.run / "policy/nodes").mkdir(parents=True)
        (self.run / f"policy/nodes/{self.parent_id}.json").write_text("{}\n")
        self.directory = f"nodes/{self.parent_id}/seed-0/trajectories"
        (self.run / self.directory).mkdir(parents=True)
        (self.run / self.directory / "deco_hop.jsonl").write_text("{}\n")
        (self.run.parent / "outside.json").write_text("{}\n")

    def _analysis(self, sources: Sequence[str]) -> dict[str, Any]:
        report = fixtures.analysis(self.node_id)
        report["evidence_interpretation"] = {
            "claims": {"execution": {"status": "supported", "prediction": "Fixture prediction.",
                                     "observed": "Synthetic fixture output.", "baseline_type": "code_parent",
                                     "sources": list(sources), "reason": "Exercise the contract only."}},
            "interpretation_status": "needs_review"}
        return report

    def _validate(self, report: dict[str, Any]) -> dict[str, Any]:
        return agents.validate("analyze", report, {}, sources_root=self.run)

    def test_a_cited_evidence_file_is_accepted(self) -> None:
        for source in (f"{self.directory}/deco_hop.jsonl", f"policy/nodes/{self.parent_id}.json",
                       f"policy/nodes/{self.parent_id}.json#claims"):
            with self.subTest(source=source):
                payload = self._validate(self._analysis([source]))
                self.assertEqual(payload["evidence_interpretation"]["claims"]["execution"]["sources"], [source])

    def test_a_cited_directory_is_refused(self) -> None:
        with self.assertRaises(AgentContractError) as raised:
            self._validate(self._analysis([self.directory]))
        self.assertIn("not a file inside the run", str(raised.exception))
        self.assertIn(self.directory, str(raised.exception))

    def test_a_citation_outside_the_run_is_refused(self) -> None:
        for source in ("../outside.json", "/etc/hostname"):
            with self.subTest(source=source):
                with self.assertRaises(AgentContractError):
                    self._validate(self._analysis([source]))

    def test_a_missing_citation_is_refused(self) -> None:
        with self.assertRaises(AgentContractError):
            self._validate(self._analysis([f"{self.directory}/median_2.jsonl"]))

    def test_without_a_run_root_citations_are_not_checked(self) -> None:
        """The check needs the run it is relative to; a fixture without one is unaffected."""
        payload = agents.validate("analyze", self._analysis([self.directory]), {})
        self.assertEqual(payload["evidence_interpretation"]["claims"]["execution"]["sources"], [self.directory])

    def test_a_curate_review_citation_is_checked_in_both_curate_modes(self) -> None:
        review = {"reason": "Exercise the contract only.",
                  "coverage": {"nodes": {self.node_id: {
                      "status": "interpreted", "gaps": [], "reason": "Exercise the contract only.",
                      "sources": [self.directory]}}}}
        report = {**fixtures.curate_report("calibrated surrogate variance"), "catalog_review": review}
        with self.assertRaises(AgentContractError):
            agents.validate("curate", report, agents.context_for("curate"), sources_root=self.run)
        with self.assertRaises(AgentContractError):
            agents.validate("curate", review, agents.context_for("curate", mode="historical_review"),
                            sources_root=self.run)

    def test_the_reports_own_node_is_not_published_yet(self) -> None:
        """Analyze is bound before ``record`` writes its node, archive and replicas."""
        for source in (f"policy/nodes/{self.node_id}.json", f"nodes/{self.node_id}/optimize.py",
                       f"policy/replicas/{self.node_id}/seed-0.json"):
            with self.subTest(source=source):
                self.assertFalse((self.run / source).exists())
                self.assertTrue(self._validate(self._analysis([source])))
        with self.assertRaises(AgentContractError):
            self._validate(self._analysis([f"nodes/{self.parent_id}/seed-0/logs"]))

    def test_search_audits_validate_and_other_seeds_fail_before_binding(self) -> None:
        write_json(self.run / 'policy/snapshot.json', {'settings': {'search_seeds': [0, 1, 2]}})
        for seed in (0, 1, 2, 20, 99):
            source = f'policy/scratch/ticket/seed-{seed}-task.json'
            write_json(self.run / source, {'seed': seed})
            with self.subTest(seed=seed):
                if seed in (0, 1, 2):
                    self.assertTrue(self._validate(self._analysis([source])))
                else:
                    with self.assertRaisesRegex(AgentContractError, 'confirmation evidence is excluded'):
                        self._validate(self._analysis([source]))

    def test_own_unpublished_evidence_still_requires_a_search_seed(self) -> None:
        write_json(self.run / 'policy/snapshot.json', {'settings': {'search_seeds': [0, 1, 2]}})
        for source in (f'nodes/{self.node_id}/seed-99/summary.json',
                       f'policy/replicas/{self.node_id}/seed-99.json'):
            with self.subTest(source=source):
                with self.assertRaisesRegex(AgentContractError, 'confirmation evidence is excluded'):
                    self._validate(self._analysis([source]))

    def test_curate_seed_sources_are_checked_in_both_modes(self) -> None:
        write_json(self.run / 'policy/snapshot.json', {'settings': {'search_seeds': [0, 1, 2]}})
        source = 'policy/scratch/ticket/seed-99-task.json'
        write_json(self.run / source, {})
        review = {'reason': 'Check seed scope before the close is frozen.',
                  'coverage': {'nodes': {self.node_id: {
                      'status': 'interpreted', 'gaps': [], 'reason': 'Fixture source.',
                      'sources': [source]}}}}
        report = {**fixtures.curate_report('calibrated surrogate variance'), 'catalog_review': review}
        for mode, payload in ((None, report), ('historical_review', review)):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(AgentContractError, 'confirmation evidence is excluded'):
                    agents.validate('curate', payload, agents.context_for('curate', mode=mode),
                                    sources_root=self.run)

    def test_a_free_field_may_hold_anything_a_role_calls_a_source(self) -> None:
        """``prediction``, ``observed`` and a measured value carry no schema at all."""
        report = self._analysis([f"policy/nodes/{self.parent_id}.json"])
        claim = report["evidence_interpretation"]["claims"]["execution"]
        claim["observed"] = {"sources": ["n-61b9b3bfb40d", self.directory]}
        claim["prediction"] = {"source_hashes": {"not a path": "irrelevant"}}
        claim["measurements"] = [{"name": "scaffold_count", "criterion": "lower is worse",
                                  "value": {"sources": [self.directory]}}]
        self.assertTrue(self._validate(report))

    def test_a_role_whose_sources_are_not_paths_is_untouched(self) -> None:
        """An Agent Search Policy cites node IDs under the same field name."""
        agents._check_cited_sources("search_policy", {"research_updates": {"goals": [
            {"goal_id": "g-1", "sources": ["n-61b9b3bfb40d", "n-c4c934fd6a68"]}]}}, self.run)


class BlueprintContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = campaign.normalize_settings(fixtures.settings())

    def test_a_production_shaped_blueprint_validates(self) -> None:
        payload = campaign.validate_blueprint(fixtures.blueprint("L01"), self.settings)
        self.assertEqual(
            payload["development_order"], ["generator", "acquisition", "integration"]
        )

    def test_a_layer_without_an_open_mechanism_is_refused(self) -> None:
        payload = fixtures.blueprint("L01")
        payload["workflow_layers"][0]["open_mechanisms"] = []
        with self.assertRaises(ProtocolError) as raised:
            agents.validate("blueprint", payload, agents.context_for("blueprint", lineage_id="L01"))
        self.assertIn("open_mechanisms", str(raised.exception))

    def test_interacting_components_must_close_with_an_integration_layer(self) -> None:
        payload = fixtures.blueprint("L01")
        payload["workflow_layers"] = payload["workflow_layers"][:2]
        payload["dependency_edges"] = [["generator", "acquisition"]]
        payload["development_order"] = ["generator", "acquisition"]
        payload["planned_waves_by_layer"] = {"generator": 1, "acquisition": 1}
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings)
        self.assertIn("integration_and_ablation", str(raised.exception))

    def test_the_integration_layer_runs_last(self) -> None:
        payload = fixtures.blueprint(
            "L01", development_order=["generator", "integration", "acquisition"]
        )
        payload["workflow_layers"][2]["upstream_dependencies"] = ["generator"]
        payload["dependency_edges"] = [["generator", "acquisition"], ["generator", "integration"]]
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings)
        self.assertIn("after the component Layers close", str(raised.exception))

    def test_a_layer_disconnected_from_the_workflow_is_refused(self) -> None:
        payload = fixtures.blueprint("L01", dependency_edges=[])
        payload["workflow_layers"][1]["upstream_dependencies"] = []
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings)
        self.assertIn("component template", str(raised.exception))

    def test_a_cyclic_or_misordered_workflow_is_refused(self) -> None:
        payload = fixtures.blueprint(
            "L01", development_order=["acquisition", "generator", "integration"]
        )
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings)
        self.assertIn("topologically ordered", str(raised.exception))

    def test_a_plan_that_exceeds_the_child_cap_is_refused(self) -> None:
        payload = fixtures.blueprint(
            "L01",
            planned_waves_by_layer={"generator": 5, "acquisition": 5, "integration": 5},
        )
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings)
        self.assertIn("Child cap allows at most", str(raised.exception))

    def test_a_stale_blueprint_version_is_refused(self) -> None:
        context = agents.context_for("blueprint", lineage_id="L01", blueprint_version=2)
        with self.assertRaises(AgentContractError) as raised:
            agents.validate("blueprint", fixtures.blueprint("L01", version=1), context)
        self.assertIn("must advance past version", str(raised.exception))

    def test_a_revision_must_record_why_the_workflow_changed(self) -> None:
        context = agents.context_for("blueprint", lineage_id="L01", blueprint_version=1)
        with self.assertRaises(AgentContractError) as raised:
            agents.validate("blueprint", fixtures.blueprint("L01", version=2), context)
        self.assertIn("record why the workflow changed", str(raised.exception))


class BlueprintRevisionTest(unittest.TestCase):
    """A Blueprint is written once. A revision is the bounded exception."""

    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)
        self.settings = self.campaign.snapshot["settings"]
        self.first = fixtures.blueprint("L01", version=1)
        campaign.validate_blueprint(self.first, self.settings)

    def revision(self, **overrides):
        payload = fixtures.blueprint(
            "L01", version=2, revision_reason="a structural result split the generator stage"
        )
        payload["layer_mapping_from_previous"] = {
            "generator": "generator",
            "acquisition": "acquisition",
            "integration": "integration",
        }
        payload.update(overrides)
        return payload

    def test_a_revision_must_map_every_previous_layer(self) -> None:
        payload = self.revision()
        del payload["layer_mapping_from_previous"]["acquisition"]
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings, previous=self.first)
        self.assertIn("does not account for layers ['acquisition']", str(raised.exception))

    def test_a_revision_without_a_mapping_at_all_is_refused(self) -> None:
        payload = self.revision()
        payload["layer_mapping_from_previous"] = None
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings, previous=self.first)
        self.assertIn("must supply layer_mapping_from_previous", str(raised.exception))

    def test_a_layer_that_keeps_its_name_keeps_what_it_does(self) -> None:
        payload = self.revision()
        payload["workflow_layers"][0]["role_in_method"] = (
            "a completely different stage that now scores candidates instead of proposing them"
        )
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings, previous=self.first)
        self.assertIn("keeps its name but changes its role_in_method", str(raised.exception))

    def test_a_mapping_onto_an_undeclared_layer_is_refused(self) -> None:
        payload = self.revision()
        payload["layer_mapping_from_previous"]["generator"] = "surrogate"
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(payload, self.settings, previous=self.first)
        self.assertIn("which this Blueprint does not declare", str(raised.exception))

    def test_a_revision_must_fit_the_budget_already_spent(self) -> None:
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.validate_blueprint(
                self.revision(), self.settings, previous=self.first, spent_waves=2
            )
        self.assertIn("already spent", str(raised.exception))

    def test_a_revision_carries_closed_layers_and_spent_waves_forward(self) -> None:
        lineage = {
            "layer_status": {"generator": "closed", "acquisition": "active", "integration": "pending"},
            "layer_waves": {"generator": 1},
        }
        status, waves = campaign.carry_layer_progress(lineage, self.revision(), self.first)
        self.assertEqual(status["generator"], "closed", "a closed Layer does not reopen")
        self.assertEqual(status["acquisition"], "active")
        self.assertEqual(waves, {"generator": 1}, "spent waves are not erased")

    def test_a_layer_the_revision_introduces_starts_fresh(self) -> None:
        payload = self.revision()
        payload["workflow_layers"][0]["layer_id"] = "generator_prior"
        payload["workflow_layers"][1]["upstream_dependencies"] = ["generator_prior"]
        payload["dependency_edges"] = [
            ["generator_prior", "acquisition"], ["acquisition", "integration"]
        ]
        payload["development_order"] = ["generator_prior", "acquisition", "integration"]
        payload["planned_waves_by_layer"] = {
            "generator_prior": 1, "acquisition": 1, "integration": 1
        }
        payload["layer_mapping_from_previous"]["generator"] = "generator_prior"
        campaign.validate_blueprint(payload, self.settings, previous=self.first)
        lineage = {"layer_status": {"generator": "closed"}, "layer_waves": {"generator": 1}}
        status, waves = campaign.carry_layer_progress(lineage, payload, self.first)
        self.assertEqual(status["generator_prior"], "closed", "the renamed Layer carries its status")
        self.assertEqual(waves["generator_prior"], 1)

    def test_a_carried_over_closed_layer_needs_no_further_wave(self) -> None:
        payload = self.revision()
        payload["planned_waves_by_layer"] = {"generator": 0, "acquisition": 1, "integration": 1}
        with self.assertRaises(campaign.CampaignError):
            campaign.validate_blueprint(payload, self.settings, previous=self.first)
        campaign.validate_blueprint(
            payload, self.settings, previous=self.first, closed_layers=["generator"]
        )

    def test_a_removed_layer_simply_disappears(self) -> None:
        payload = self.revision()
        payload["workflow_layers"] = [
            layer for layer in payload["workflow_layers"] if layer["layer_id"] != "acquisition"
        ]
        payload["workflow_layers"][1]["upstream_dependencies"] = ["generator"]
        payload["dependency_edges"] = [["generator", "integration"]]
        payload["development_order"] = ["generator", "integration"]
        payload["planned_waves_by_layer"] = {"generator": 1, "integration": 1}
        payload["layer_mapping_from_previous"]["acquisition"] = None
        campaign.validate_blueprint(payload, self.settings, previous=self.first)
        status, _waves = campaign.carry_layer_progress(
            {"layer_status": {"acquisition": "closed"}, "layer_waves": {}}, payload, self.first
        )
        self.assertNotIn("acquisition", status)

    def test_a_revision_waits_for_the_open_wave_to_close(self) -> None:
        snapshot = dict(self.campaign.snapshot)
        snapshot["lineages"]["L01"]["state"] = "development_active"
        snapshot["tickets"] = {
            "t1": {"ticket_id": "t1", "lineage_id": "L01", "status": "running"}
        }
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.apply_blueprint(snapshot, "L01", self.revision(), self.first)
        self.assertIn("wave boundary", str(raised.exception))


class CurateContractTest(unittest.TestCase):
    def test_curate_may_not_select_an_anchor(self) -> None:
        report = fixtures.curate_report("information-gain acquisition")
        report["selected_anchor"] = "n-000000000001"
        with self.assertRaises(ProtocolError):
            agents.validate("curate", report, agents.context_for("curate"))

    def test_a_saturation_warning_is_a_valid_report(self) -> None:
        payload = agents.validate(
            "curate",
            fixtures.curate_report("latent interpolation", saturation="saturated"),
            agents.context_for("curate"),
        )
        self.assertEqual(payload["saturation"]["status"], "saturated")


class SearchPolicyContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.context = agents.context_for(
            "search_policy",
            evidence_view={"nodes": {"n-000000000001": {}}, "clusters": {}},
        )
        self.policy = {
            "policy_summary": "probe whether calibrated variance limits the acquisition stage here",
            "cited_evidence_node_ids": ["n-000000000001"],
            "curate_findings_used": [],
            "portfolio": [
                {
                    "kind": "improve",
                    "role": "structural",
                    "parent_node_id": "n-000000000001",
                    "objective": "replace the acquisition rule with an information-gain criterion",
                }
            ],
            "allocation_rationale": "the single slot goes to the best supported structural question",
            "injection_disposition": {"status": "none_active", "reason": "no injection is active"},
        }

    def test_a_production_shaped_policy_validates(self) -> None:
        agents.validate("search_policy", self.policy, self.context)

    def test_a_policy_may_not_restate_a_frozen_rule(self) -> None:
        broken = dict(self.policy, search_seeds=[0, 1, 2, 3])
        with self.assertRaises(ProtocolError):
            agents.validate("search_policy", broken, self.context)

    def test_a_policy_may_not_claim_a_missing_injection(self) -> None:
        broken = dict(
            self.policy,
            injection_disposition={"status": "used", "reason": "the human asked for this probe"},
        )
        with self.assertRaises(AgentContractError) as raised:
            agents.validate("search_policy", broken, self.context)
        self.assertIn("No Round Injection", str(raised.exception).replace("no R", "No R"))

    def test_a_policy_targeting_another_lineage_is_refused_at_planning(self) -> None:
        instance, handle = fixtures.temporary_campaign()
        self.addCleanup(handle.cleanup)
        instance.run_discovery()
        instance.run_development()
        lineage_id = instance.enter_depth()
        instance.open_epoch(2)
        instance.run_baseline(lineage_id)
        other = next(
            node
            for node, record in instance.view()["nodes"].items()
            if record["lineage_id"] != lineage_id
        )
        anchor = instance.snapshot["lineages"][lineage_id]["anchor"]
        policy = instance.depth_policy(anchor)
        policy["portfolio"][0]["parent_node_id"] = other
        with self.assertRaises(campaign.CampaignError) as raised:
            instance.plan(policy)
        self.assertIn("human-selected lineage", str(raised.exception))

    def test_a_round_can_defer_needed_ablation_within_the_window(self) -> None:
        instance, handle = fixtures.temporary_campaign()
        self.addCleanup(handle.cleanup)
        instance.run_discovery()
        instance.run_development()
        lineage_id = instance.enter_depth()
        instance.open_epoch(2)
        instance.run_baseline(lineage_id)
        anchor = instance.snapshot["lineages"][lineage_id]["anchor"]
        policy = instance.depth_policy(anchor)
        policy["portfolio"] = policy["portfolio"][:1]
        plan = instance.plan(policy)
        self.assertEqual(len(plan['tickets']), 1)
        self.assertTrue(plan['window_ablation_mechanisms'])


class AnchorSelectorContractTest(unittest.TestCase):
    def test_selection_outside_the_shortlist_is_refused(self) -> None:
        context = agents.context_for(
            "anchor_selector",
            eligible_shortlist={"candidates": ["n-000000000001"]},
        )
        with self.assertRaises(AgentContractError):
            agents.validate(
                "anchor_selector",
                fixtures.anchor_decision(action="select_anchor", selected_anchor="n-0000000000ff"),
                context,
            )

    def test_a_selector_may_not_restate_a_frozen_rule(self) -> None:
        context = agents.context_for("anchor_selector", eligible_shortlist={"candidates": []})
        broken = fixtures.anchor_decision(oracle_budget_per_task=600)
        with self.assertRaises(ProtocolError):
            agents.validate("anchor_selector", broken, context)


class AnalysisFindingTest(unittest.TestCase):
    """The finding a person reads is a contract field, not a convention."""

    def setUp(self) -> None:
        self.node_id = "n-000000000001"
        self.context = agents.context_for("analyze", node_id=self.node_id)

    def test_a_report_without_a_readable_finding_is_refused(self) -> None:
        report = fixtures.analysis(self.node_id)
        report.pop("finding_summary")
        with self.assertRaises(ProtocolError):
            agents.validate("analyze", report, self.context)

    def test_every_part_of_the_finding_is_required(self) -> None:
        for field in ("headline", "results", "insights"):
            with self.subTest(field=field):
                report = fixtures.analysis(self.node_id)
                report["finding_summary"].pop(field)
                with self.assertRaises(ProtocolError):
                    agents.validate("analyze", report, self.context)

    def test_the_finding_does_not_restate_the_change(self) -> None:
        """The approach already told the reader what changed; this is the outcome."""
        report = fixtures.analysis(self.node_id)
        report["finding_summary"]["what_changed"] = "the acquisition was replaced"
        with self.assertRaises(ProtocolError):
            agents.validate("analyze", report, self.context)

    def test_the_headline_stays_one_line_but_the_body_does_not(self) -> None:
        report = fixtures.analysis(self.node_id)
        report["finding_summary"]["headline"] = "h" * 300
        with self.assertRaises(ProtocolError):
            agents.validate("analyze", report, self.context)

        generous = fixtures.analysis(self.node_id)
        generous["finding_summary"]["results"] = "detail. " * 900
        agents.validate("analyze", generous, self.context)


class MolecularContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.node_id = "n-000000000001"
        self.context = agents.context_for(
            "molecular",
            node_id=self.node_id,
            task_ids=list(fixtures.TASKS),
            molecular_digest=fixtures.molecular_digest(),
        )

    def test_a_production_shaped_report_validates(self) -> None:
        payload = agents.validate(
            "molecular", fixtures.molecular_report(self.node_id), self.context
        )
        self.assertEqual(payload["chemistry_quality"]["aromaticity"], "absent")

    def test_it_must_name_the_node_the_ticket_produced(self) -> None:
        with self.assertRaises(AgentContractError):
            agents.validate(
                "molecular", fixtures.molecular_report("n-0000000000ff"), self.context
            )

    def test_an_invented_molecule_is_refused(self) -> None:
        report = fixtures.molecular_report(self.node_id)
        report["per_task"][0]["cited_smiles"] = ["c1ccccc1NCCO"]
        with self.assertRaises(AgentContractError):
            agents.validate("molecular", report, self.context)

    def test_a_task_the_digest_does_not_cover_is_refused(self) -> None:
        report = fixtures.molecular_report(self.node_id)
        report["per_task"][0]["task"] = "median_2"
        with self.assertRaises(AgentContractError):
            agents.validate("molecular", report, self.context)

    def test_transferable_guidance_may_not_name_an_objective(self) -> None:
        """The optimizer is task-agnostic, so task-specific guidance is unusable."""
        for field in ("gap", "evidence", "generator_implication"):
            with self.subTest(field=field):
                report = fixtures.molecular_report(self.node_id)
                report["transferable_gaps"][0][field] = (
                    "the drd2_docking objective rewards a basic piperazine nitrogen"
                )
                with self.assertRaises(AgentContractError):
                    agents.validate("molecular", report, self.context)

    def test_a_per_task_block_may_name_its_own_task(self) -> None:
        """Description is for a human reader and is allowed to be specific."""
        report = fixtures.molecular_report(self.node_id)
        report["per_task"][0]["generated_character"] = (
            "The drd2_docking molecules are long acyclic chains with no ring closure."
        )
        agents.validate("molecular", report, self.context)

    def test_it_may_not_carry_a_score_or_a_selection(self) -> None:
        report = fixtures.molecular_report(self.node_id, macro_mean=0.51)
        with self.assertRaises(ProtocolError):
            agents.validate("molecular", report, self.context)


class ResearchIntentApproachTest(unittest.TestCase):
    """The plan a person reads is a contract field, not a convention."""

    def setUp(self) -> None:
        self.context = agents.context_for(
            "improve",
            evidence_view={"nodes": {}, "clusters": {}},
            suggestion_batch_size=10,
            minimum_mean_effect=0.001,
        )

    def test_an_intent_without_an_approach_is_refused(self) -> None:
        payload = fixtures.intent()
        payload.pop("approach")
        with self.assertRaises(ProtocolError):
            agents.validate("improve", payload, self.context)

    def test_both_halves_of_the_approach_are_required(self) -> None:
        for field in ("method_basis", "novelty"):
            with self.subTest(field=field):
                payload = fixtures.intent()
                payload["approach"].pop(field)
                with self.assertRaises(ProtocolError):
                    agents.validate("improve", payload, self.context)

    def test_a_one_word_approach_is_refused(self) -> None:
        payload = fixtures.intent()
        payload["approach"]["novelty"] = "faster"
        with self.assertRaises(ProtocolError):
            agents.validate("improve", payload, self.context)

    def test_the_approach_has_no_length_ceiling(self) -> None:
        payload = fixtures.intent()
        payload["approach"]["method_basis"] = "the surrogate is refit each round. " * 200
        agents.validate("improve", payload, self.context)


if __name__ == "__main__":
    unittest.main()
