"""Read the published catalog's summary, not live analytics or source data.

The Part 4 catalog is atomically replaced and its summary is self-contained.
Reading it directly avoids opening an exclusive analytics AccessSession for
metadata only. No publication validation or freshness is implied. Cache only
an immutable summary, never the full JSON or any analytics tables.
"""
from dataclasses import dataclass
from datetime import datetime
import json
import logging
from pathlib import Path
from threading import Lock

LOG = logging.getLogger(__name__)
SUMMARY_KEYS = ('competitions', 'games', 'teams', 'players', 'jobs', 'tables',
                'quality', 'errors', 'multi_rapm_cohorts', 'snapshot_manifests')


@dataclass(frozen=True)
class CatalogStatus:
    state: str
    message: str
    created_utc: str | None = None
    source_freshness: str | None = None
    counts: tuple[tuple[str, int], ...] = ()

    def count(self, name):
        return dict(self.counts).get(name)


def _signature(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _parse_summary(report):
    if not isinstance(report, dict) or type(report.get('schema_version')) is not int or report['schema_version'] != 1 or report.get('scope') != 'ALL':
        raise ValueError('Unsupported catalog schema or scope')
    created = report['created_utc']
    if not isinstance(created, str) or datetime.fromisoformat(created).utcoffset() is None:
        raise ValueError('Catalog timestamp must be timezone aware')
    freshness = report['source_freshness']
    if not isinstance(freshness, str) or not freshness:
        raise ValueError('Invalid source freshness')
    summary = report['summary']
    if not isinstance(summary, dict) or any(type(summary.get(k)) is not int or summary[k] < 0 for k in SUMMARY_KEYS):
        raise ValueError('Missing or invalid catalog summary counts')
    # Catalog lists are already parsed; cheaply check declared counts without scanning rows.
    for key in SUMMARY_KEYS:
        if key == 'snapshot_manifests':
            continue
        index = 'multi_rapm' if key == 'multi_rapm_cohorts' else key
        if not isinstance(report.get(index), list) or len(report[index]) != summary[key]:
            raise ValueError(f'Catalog summary count mismatch: {key}')
    if summary['snapshot_manifests'] > summary['competitions']:
        raise ValueError('Invalid reconstruction manifest count')
    state = 'CATALOG_WARNINGS' if summary['errors'] else 'CATALOG_AVAILABLE' if summary['competitions'] else 'CATALOG_EMPTY'
    message = {
        'CATALOG_AVAILABLE': 'Published catalog snapshot available.',
        'CATALOG_WARNINGS': 'Published catalog contains recorded errors. Check coverage before interpreting statistics.',
        'CATALOG_EMPTY': 'The published catalog contains no competitions.',
    }[state]
    return CatalogStatus(state, message, created, freshness, tuple((k, summary[k]) for k in SUMMARY_KEYS))


class CatalogStatusService:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / 'materialized' / 'catalog' / 'global_catalog.json'
        self._lock = Lock()
        self._key = None
        self._cached = None

    def read(self):
        with self._lock:
            try:
                before = _signature(self.path.stat())
                if before == self._key and self._cached is not None:
                    return self._cached
                # The producer uses atomic replacement; detect changes across reads.
                with self.path.open(encoding='utf-8') as stream:
                    result = _parse_summary(json.load(stream))
                if before != _signature(self.path.stat()):
                    raise OSError('Catalog changed during read; retry')
            except FileNotFoundError:
                self._key = self._cached = None
                return CatalogStatus('CATALOG_MISSING', 'No published catalog found. Install or build a local dataset to explore analytics.')
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                self._key = self._cached = None
                LOG.warning('Could not read dashboard catalog summary', exc_info=True)
                return CatalogStatus('CATALOG_ERROR', 'The catalog could not be read. Retry or inspect the local application log.')
            self._key, self._cached = before, result
            return result
