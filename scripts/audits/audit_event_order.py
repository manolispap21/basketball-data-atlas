"""Read-only ordering audit of collected games; does not rewrite game data."""
import argparse
import csv
from collections import Counter
from pathlib import Path
from collectors.raw_storage import read_raw, validate_identity
from processing.event_order import inspect_event_order

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = args.root / "metadata/catalog_audit/cloud_full/collection_report.csv"
    with report.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["collection_status"] in {"COLLECTED","COLLECTED_REVIEW"}]
    results = []
    counts = Counter()
    for i,r in enumerate(rows,1):
        comp, game = r["competition_id"], r["game_id"]
        result = dict(competition_id=comp,game_id=game,year=r["year"],
                      statistic_system=r["statistic_system"],collection_status=r["collection_status"])
        try:
            raw = read_raw(args.root/"raw"/comp/game/"raw.json.gz")
            validate_identity(raw,comp,game)
            _, detail = inspect_event_order(raw)
            result.update(detail)
        except Exception as exc:
            result.update(order_status="ERROR",order_reason=f"{type(exc).__name__}: {exc}")
        results.append(result)
        counts[result["order_status"]] += 1
        if i % 1000 == 0:
            print(f"[{i}/{len(rows)}] {dict(counts)}",flush=True)
    fields = list(dict.fromkeys(k for r in results for k in r))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(results)
    print("--- EVENT ORDER AUDIT ---")
    print("Games:",len(rows))
    for k,v in sorted(counts.items()): print(f"{k}: {v}")
    print("Report:",args.output)

if __name__ == "__main__":
    main()
