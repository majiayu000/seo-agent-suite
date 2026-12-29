# SEO Audit Report Template

Use the sections relevant to this audit or brief. Omit inapplicable optional
fields; mark required but unavailable evidence as unknown rather than leaving
an apparent pass. Evidence links and artifacts must be free of credentials.

## Summary

- Target:
- Collected at (timestamp and timezone):
- Revision / deployment inspected (or unknown):
- Scope (URLs/pages, raw HTML or rendered coverage, device; truncation/limits):
- Data sources and raw evidence paths / URLs:
- Overall status:

For each metric used, record its applicable window, market/language, device,
engine/platform, query/page scope, and aggregation or sample denominator.
Only include dimensions that apply; distinguish retrieval time from the
measurement period and record unavailable dimensions or incomplete data.

## Findings

| Severity | Confidence | Surface | Finding | Evidence path / URL | Specific action | Retest / done criterion |
|---|---|---|---|---|---|---|
| High | Confirmed |  |  |  |  |  |

Confidence values:

- `Confirmed`: directly verified from current evidence.
- `Likely`: strongly indicated but not directly measured.
- `Hypothesis`: plausible recommendation that needs more data.

## Content Brief (When Applicable)

- Target user and task / what the reader should be able to complete:
- Target market/language and engine/platform:
- Current SERP evidence (date, device, result URLs and dominant format) and product fit:
- Existing pages considered; original contribution and version/claim proof:

| Query | User task | Current / target URL | Update / merge / new and reason | Evidence / confidence |
|---|---|---|---|---|
|  |  |  |  |  |

Reuse Shipwise's existing keyword map when available; do not duplicate its tier
definitions. This table also works for a standalone brief.

## Offsite Brand Evidence (When Applicable)

- Identity anchors and excluded name collisions:
- Search queries/tool, language/market, collected at, result depth and limits:
- Candidate/fetched/matched/excluded/unverified counts and denominator;
  deduplication of mirrors, shared origins and language variants:

| Source URL | Ownership / relationship | Identity evidence | Mention context / original or copied | Link destination / rel / current status | Collected at / fresh or cached | Confidence / action / retest |
|---|---|---|---|---|---|---|
|  | owned / third-party / unknown |  |  |  |  |  |

Count a directory listing or mirror as that observation, not an independent
endorsement. Mark fields that could not be inspected unknown. State backlink
index, search coverage and AI visibility as unmeasured unless their own
measurement sources were used.

## Boundaries

State measured, inferred, unknown, or not in scope for indexing, rankings,
keyword volume, backlinks, and AI visibility. List manual/auth/data blockers
only for the conclusions they prevent. Crawl or content readiness alone does
not establish any of those outcomes.

For repository work, record each applicable state independently with source,
retrieval time and inspected revision/version: source merged; exact registry
package/version linked to this repository; artifact/install check; GitHub
Release; site deployment; engine index observation. Use unknown when unmeasured
and not applicable for private/source-only channels. A merge, a same-name
registry result, a Release or a live page cannot establish another state.

## Next Actions

List concrete actions with target URL/file, owner when relevant, retest command
or tool, and the observable completion criterion. Use the existing Shipwise
project report/proof links for handoff when present.

## Follow-up (After A Change)

| Change / target | Before evidence | After evidence / retest result | Live deployment | Indexing observation | Effect observation |
|---|---|---|---|---|---|
|  |  |  | pending / observed / unknown | pending / observed / not in scope | pending / observed / not in scope |

Compare the same scope and measurement method; record deployments and changed
conditions. Keep local verification, the change served on the live site, engine
indexing, and traffic/conversion or citation effects separate. A passing
retest completes the fix criterion, not a ranking promise; schedule later
observations only when the task includes them.

## Packaged Page Comparison Metadata

For a newly collected packaged site report, retain its additive `comparison`
block alongside legacy findings. Label its scope as five raw-HTML lexical
presence checks, not all SEO issues. Record exact requested/effective URLs,
known/unknown collection policy, and collection completion separately from SEO
status. Resources are excluded with unknown coverage.

Keep the collection dates for context. Age alone does not make a pair
incomparable: complete site reports with matching supported ruleset revisions
(v1 with v1, or v2 with v2) can pass the [offline comparison gates](offline-comparison.md).
Reports without comparison metadata, mixed revisions and repository reports
are incomparable. Do not retrofit metadata or infer repo identity from a path.
