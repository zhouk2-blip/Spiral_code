"""Schema pattern semantics through research-intent validation."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from src.protocol import policy_core
from src.protocol.policy_core import ProtocolError, agents
from src.protocol.policy_core.agents import AgentContractError
from tests import fixtures


class SchemaPatternTest(unittest.TestCase):
    def setUp(self):
        self.context = agents.context_for(
            "improve", stage="research_in_depth", require_literature_review=True,
            evidence_view={"nodes": {"n-000000000001": {}}, "clusters": {}},
            suggestion_batch_size=10, minimum_mean_effect=0.001,
        )

    def reviewed_intent(self, url):
        payload = fixtures.intent()
        payload["literature_review"]["sources"] = [{
            "title": "HTTPS source validation fixture",
            "url": url,
            "finding": "This fixture exercises publication URL validation.",
            "applicability": "Schema checks only; no scientific result is asserted.",
        }]
        return payload

    def test_complete_https_source_url_is_accepted(self):
        payload = self.reviewed_intent("https://json-schema.org/draft/2020-12/json-schema-core")
        self.assertEqual(agents.validate("improve", payload, self.context), payload)

    def test_https_query_and_fragment_are_accepted(self):
        payload = self.reviewed_intent("https://arxiv.org/abs/2110.11665?download=1#section-4")
        agents.validate("improve", payload, self.context)

    def test_http_source_is_rejected(self):
        with self.assertRaises(ProtocolError):
            agents.validate("improve", self.reviewed_intent("http://json-schema.org/reference"), self.context)

    def test_https_prefix_cannot_appear_after_garbage(self):
        with self.assertRaises(ProtocolError):
            agents.validate("improve", self.reviewed_intent("garbagehttps://json-schema.org/reference"), self.context)

    def test_bare_https_prefix_still_fails_minimum_length(self):
        with self.assertRaises(ProtocolError):
            agents.validate("improve", self.reviewed_intent("https://"), self.context)

    def test_fully_anchored_node_identifiers_remain_strict(self):
        policy_core.validate_payload("node_id", "n-0123456789ab")
        for value in ["prefixn-0123456789ab", "n-0123456789absuffix", "n-0123456789AB"]:
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                policy_core.validate_payload("node_id", value)

    def test_pattern_without_anchors_matches_within_string(self):
        with patch.dict(policy_core._SCHEMA_CACHE, {"$defs": {
            "pattern_probe": {"type": "string", "pattern": "es"}
        }}, clear=True):
            policy_core.validate_payload("pattern_probe", "expression")
            with self.assertRaises(ProtocolError):
                policy_core.validate_payload("pattern_probe", "apple")

    def test_valid_source_does_not_relax_frozen_batch(self):
        payload = self.reviewed_intent("https://json-schema.org/reference")
        payload["oracle_suggestion_batch_size"] = 5
        with self.assertRaisesRegex(AgentContractError, "frozen stage profile"):
            agents.validate("improve", payload, self.context)

    def test_valid_source_does_not_admit_unknown_evidence(self):
        payload = self.reviewed_intent("https://json-schema.org/reference")
        payload["used_evidence_node_ids"] = ["n-ffffffffffff"]
        with self.assertRaisesRegex(AgentContractError, "unknown evidence"):
            agents.validate("improve", payload, self.context)
