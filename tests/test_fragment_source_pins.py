"""Fragment citations retain whole-file evidence pins at every close boundary."""
import copy
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, agents, close_recovery, write_json
from src.protocol.policy_core import file_sha256
from tests import test_research_catalog as fixtures


class FragmentSourcePinTest(unittest.TestCase):
    node = fixtures.CatalogTest.node
    setUp = fixtures.CatalogTest.setUp

    def review(self, source, digest):
        return {'reason': 'Pin the complete evidence file behind a citation.',
                'source_hashes': {source: digest}}

    def boundaries(self):
        return {'catalog': self.store.build,
                'close recovery': lambda review: close_recovery._unchanged_sources(
                    self.root, {'catalog_review': review})}

    def test_validated_fragment_pins_build_and_recover_without_rewriting_the_review(self):
        relative = 'policy/nodes/n-bbbbbbbbbbbb.json'
        digest = file_sha256(self.root.parent / relative)
        for suffix in ('', '#mechanism_result', '#research_intent/mechanism'):
            with self.subTest(suffix=suffix):
                review = self.review(relative + suffix, digest)
                original = copy.deepcopy(review)
                agents.validate('curate', review,
                                agents.context_for('curate', mode='historical_review'),
                                sources_root=self.root.parent)
                release = self.store.build(review)
                self.store.validate(release)
                self.assertEqual(release['source_manifest'][relative], digest)
                close_recovery._unchanged_sources(self.root, {'catalog_review': review})
                self.assertEqual(review, original)
                self.assertEqual(self.store.build(review)['version'], release['version'])

    def test_invalid_fragment_pins_remain_rejected_at_both_boundaries(self):
        relative = 'policy/nodes/n-bbbbbbbbbbbb.json'
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside) / 'evidence.json'
            write_json(external, {'outside': True})
            link = self.root / 'external.json'
            link.symlink_to(external)
            cases = {
                'wrong digest': (relative + '#mechanism_result', '0' * 64),
                'missing file': ('policy/missing.json#claims', '0' * 64),
                'directory': ('policy/nodes#claims', '0' * 64),
                'absolute outside': (str(external) + '#outside', file_sha256(external)),
                'relative outside': ('../' + external.parent.name + '/evidence.json#outside', file_sha256(external)),
                'symlink outside': ('policy/external.json#outside', file_sha256(external)),
            }
            for label, (source, digest) in cases.items():
                for boundary, check in self.boundaries().items():
                    with self.subTest(case=label, boundary=boundary):
                        with self.assertRaises(ProtocolError):
                            check(self.review(source, digest))

    def test_a_change_outside_the_cited_fragment_still_invalidates_the_pin(self):
        source = self.root / 'evidence.json'
        write_json(source, {'selected': 'unchanged', 'other': 1})
        review = self.review('policy/evidence.json#selected', file_sha256(source))
        write_json(source, {'selected': 'unchanged', 'other': 2})
        for boundary, check in self.boundaries().items():
            with self.subTest(boundary=boundary):
                with self.assertRaises(ProtocolError):
                    check(review)
