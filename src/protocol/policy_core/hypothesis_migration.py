"""Build an additive adoption record from a settled pre-hypothesis campaign."""
from __future__ import annotations

from . import ProtocolError, canonical_hash, read_json
from . import campaign, hypotheses, knowledge_campaign


def preview(policy, snapshot, view, assignments):
    tree = hypotheses.initialize(campaign.global_objective(snapshot)['research_question'])
    # A historical method thesis is an original, untested claim. Preserve the
    # authoritative proposal on its lineage and index its actual experiments.
    for lid, lineage in snapshot['lineages'].items():
        proposal = lineage.get('method_proposal')
        if not proposal:
            continue
        ident = 'h-' + lid
        row = tree['nodes'][ident] = hypotheses.node('root', lid, proposal['method_thesis'])
        row['historical_proposal'] = {'lineage_id': lid, 'proposal_hash': canonical_hash(proposal),
                                      'assessment': 'unknown'}
        row['historical_node_ids'] = sorted(nid for nid, record in view['nodes'].items()
                                            if record.get('lineage_id') == lid)
    archive = {}
    findings = {}
    config = knowledge_campaign.settings(policy)
    if config:
        store = knowledge_campaign.tree(policy)
        if not store.root.is_dir():
            raise ProtocolError('configured historical knowledge tree is unavailable')
        seq = store.latest()
        state = store.view(seq)
        archive = {'tree': state, 'patches': store.patches(seq), 'scenarios': store.scenarios(),
                   'aliases': knowledge_campaign.aliases(policy), 'settings': config}
        visible = state if config['read_foreign'] else knowledge_campaign.own_state(state, policy.parent.name)
        findings = visible['insights']
    if not isinstance(assignments, dict) or set(assignments) - findings.keys():
        raise ProtocolError('migration mapping must name existing historical insight IDs')
    for ident, target in assignments.items():
        if not isinstance(target, str) or target not in tree['nodes']:
            raise ProtocolError('migration mapping must name a campaign hypothesis')
        tree['nodes'][target].setdefault('historical_findings', []).append(ident)
    tree['historical_findings'] = findings
    tree['unassigned_findings'] = sorted(findings.keys() - assignments.keys())
    receipt = {'source_sequence': snapshot['sequence'], 'knowledge_sequence': archive.get('tree', {}).get('seq'),
               'archive_hash': canonical_hash(archive), 'mapping': assignments,
               'directions': sorted(tree['nodes'].keys() - {'root'}),
               'unassigned': tree['unassigned_findings']}
    tree['adoption'] = receipt
    return tree, archive, receipt
