"""Expose publication, integrity checking, and contextual reading-room actions."""
from . import blind, intake, locator, projection, semantics, verify


def configure(db):
    intake.setup(db)
    projection.setup(db)
    verify.setup(db)
    locator.setup(db)
    blind.setup(db)


ACTIONS = {
    'stage-kiln-fault-sheet': intake.stage,
    'publish-kiln-vocabulary': projection.project,
    'resolve-kiln-fault': locator.search,
    'check-firing-clause-overlaps': verify.run,
    'record-kiln-rewrite': locator.keep,
    'show-kiln-phase-vocabulary': semantics.phase_vocabulary,
    'preview-firing-contexts': semantics.thermo_clause_preview,
    'source-rejections': intake.rejection_report,
    'read-source-line': intake.line_at,
    'delivery-manifest': intake.manifest,
    'restore-publication': projection.restore,
    'preview-source-correction': projection.preview,
    'publication-omissions': projection.omissions,
    'source-history': projection.timeline,
    'publication-coverage': projection.coverage_by_edition,
    'browse-source-scope': locator.browse,
    'read-reading-trace': locator.trace_details,
    'replay-reading-trace': locator.replay,
    'review-reading-trace': locator.review,
    'compare-lookup-window': locator.lookup_window,
    'open-reading-traces': locator.open_traces,
    'read-integrity-report': verify.inspect,
    'compare-integrity-reports': verify.compare,
    'list-integrity-reports': verify.listings,
    'open-repair-case': verify.open_case,
    'resolve-repair-case': verify.finish_case,
    'track-recurring-findings': verify.recurring_issues,
    'open-proof-sheet': blind.open_sheet,
    'read-proof-sheet': blind.read_sheet,
    'open-blind-round': blind.open_round,
    'read-blind-round': blind.read_round,
    'publish-blind-bulletin': blind.publish,
    'read-blind-bulletin': blind.read_issue,
    'list-blind-bulletins': blind.list_issues,
}

# Aliases used by the editorial desk, the kiln crew and the proofreaders.
ACTIONS.update({
    'open-draft-sheet': blind.open_sheet,
    'open-proof-draft': blind.open_sheet,
    'read-draft-sheet': blind.read_sheet,
    'open-blind-draft': blind.open_round,
    'read-blind-draft': blind.read_round,
    'issue-blind-bulletin': blind.publish,
    'get-blind-bulletin': blind.read_issue,
})

REPLAY_ACTIONS = set()
