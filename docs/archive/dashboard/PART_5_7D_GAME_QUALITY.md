# Part 5.7D — Game Center integration and reconciliation

Game detail routes now have anchor navigation to box scores, play-by-play, flow/shots, and game-specific quality checks. The quality panel is explicit opt-in (Run / refresh game quality checks); the previous panels keep their own loading policies.

## Read and validation contract

The existing box and flow assemblers are reused with the same validators. For an audit, all published reads run in one QueryService session (existing lock, receipt validation, bounded pagination). The processed PBP is read separately via its existing bounded reader. There is no claim of an atomic snapshot across the collector and publications, or that the independently loaded UI panels display these same receipts. No writes, rebuilds, source freshness check, or fallback.

Checks compare observed A/B IDs, final box versus flow score, last PBP row source/running score where both IDs and both scores are present, complete box period count versus flow duration, individual period points, shot identity and FGA/FGM per side, and played player points. The last PBP row is not guaranteed to represent the final result; no carry-forward. No shot rows on a side is not treated as zero attempts. Unknown player participation prevents the player points check for that side. A player sum discrepancy may reflect team scoring or incomplete coverage. Mismatched identity blocks score comparisons; duration discrepancy blocks period comparisons. Missing or unavailable values produce NOT_CHECKED. Receipt/hash and row counts accompany the result. Independent sections that fail structural validation are reported without fabricating values. MATCH means only agreement on the compared fields.

## QA

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` (299 tests expected on the baseline) and full `python -m unittest discover -s tests` (846 expected, 4 known Windows skips). Start `python -m dashboard`, hard refresh, visit `/games/208943/127101`. Test all anchors and Run / refresh game quality checks. Inspect receipt details and match/mismatch/not-checked states; compare a game with overtime, a game without PBP, and a future game. Verify preceding panels still work independently. This patch has not been browser-tested in the build environment.
