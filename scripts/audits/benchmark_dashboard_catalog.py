"""Measure real catalog discovery locally; read-only, no publication scan."""
from argparse import ArgumentParser
from time import perf_counter
from dashboard.config import DEFAULT_DATA_DIR
from dashboard.services.entity_catalog import EntityCatalog


def main():
    p=ArgumentParser(description=__doc__); p.add_argument('--data-dir',default=DEFAULT_DATA_DIR); args=p.parse_args()
    service=EntityCatalog(args.data_dir)
    for query,kind in [('', 'competitions'), ('EuroBasket 2025','competitions'), ('Antetokounmpo','players'), ('Greece','teams'), ('GRE ESP','games'), ('208853','players'), ('','players')]:
        start=perf_counter(); result=service.search(query,kind); elapsed=(perf_counter()-start)*1000
        print(f'{kind:14} {query or "(browse)":22} | {elapsed:9.2f} ms | {result.total:7,} matches | {result.state}')
        if result.created_utc is None: return 1
    return 0


if __name__=='__main__': raise SystemExit(main())
