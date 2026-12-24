# Competition family filter (Part 5.3B follow-up)

Competition browsing now distinguishes a derived competition family (displayed as
Competition), the existing Season facet, and the optional exact Edition (ID).
Family and season filters apply to all entity types; edition IDs and all entity
URLs and analytics lookups remain unchanged. Exact edition filters intentionally
remain AND conditions: clear Edition (ID) before browsing other seasons.

The published global catalog does not expose a provider family ID. Family keys
are derived from normalized official names, removing standalone year/range tokens
only when the published season supports them, and exact normalized gender, age,
zone, type and discipline metadata. Qualifiers, divisions and age labels are not
stripped. Missing names or flagged conflicting metadata remain separate editions.
Name changes, inconsistent metadata or unmatched season strings can leave separate
families. The keys are not official entity identities and must not be used in
analytics aggregation. No catalog regeneration or analytics recomputation is needed.

Regression: test_dashboard_competition_families.py; existing catalog filter tests
continue to exercise the exact edition facet. Browser verification and real catalog
family membership should be checked locally.
