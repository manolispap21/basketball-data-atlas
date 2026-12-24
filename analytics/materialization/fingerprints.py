"""Read-only source identities for competition jobs; no reconstruction or table decoding."""
from pathlib import Path
import csv
import hashlib
import json
from importlib.metadata import version, PackageNotFoundError
import sys


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True, allow_nan=False).encode()).hexdigest()


class SourceError(ValueError):
    pass


class FileDigests:
    """One content read per unchanged file per plan, never trust timestamps across runs."""
    def __init__(self):
        self.cache = {}

    def file(self, path):
        path = Path(path)
        try:
            before = path.stat()
        except FileNotFoundError:
            return None
        stamp = (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
        key = (path, stamp)
        if key not in self.cache:
            h = hashlib.sha256()
            with path.open('rb') as f:
                for block in iter(lambda: f.read(1024 * 1024), b''):
                    h.update(block)
            after = path.stat()
            if stamp != (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_ino):
                raise SourceError(f'Source changed while reading: {path}')
            self.cache[key] = h.hexdigest()
        return self.cache[key]


def engine_identity(files, package=None):
    """Conservative shared engine version, including dependency-library versions."""
    package = Path(package) if package else Path(__file__).resolve().parents[1]
    versions = {}
    for name in ('pandas', 'numpy', 'pyarrow', 'scipy', 'scikit-learn'):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = None
    sources = {p.name: files.file(p) for p in sorted(package.glob('*.py'))}
    # Changes in the planning/adapter contract also invalidate prior results.
    sources.update({'materialization/' + p.name: files.file(p)
                    for p in sorted((package/'materialization').glob('*.py'))})
    return digest({'sources': sources, 'libraries': versions,
                   'python': list(sys.version_info[:3])})


def completed_games(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not {'game_id', 'status_code'} <= set(reader.fieldnames or ()):
            raise SourceError('Schedule missing game_id/status_code')
        seen, completed = set(), []
        for row in reader:
            try:
                game = int(row['game_id'])
            except (TypeError, ValueError):
                raise SourceError('Invalid schedule game ID') from None
            if game <= 0 or game in seen:
                raise SourceError('Invalid or duplicate schedule game ID')
            seen.add(game)
            if row['status_code'] in ('VALID', 'CLOS'):
                completed.append(game)
    return tuple(sorted(completed))


class CompetitionSources:
    def __init__(self, data, competition, files):
        self.data, self.comp, self.files = Path(data), competition, files
        self.schedule = self.data/'metadata'/str(competition)/'schedule.csv'
        self.root = self.data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(competition)
        self._games = None
        self._schedule_hash = None
        self._manifest = None
        self._manifest_hash = None

    def schedule_inputs(self):
        if self._games is None:
            self._schedule_hash = self.files.file(self.schedule)
            if self._schedule_hash is None:
                return None, ()
            self._games = completed_games(self.schedule)
            if self.files.file(self.schedule) != self._schedule_hash:
                raise SourceError('Schedule changed while reading')
        return self._schedule_hash, self._games

    def processed(self, tables, games):
        return {name: {str(g): self.files.file(self.data/'processed'/str(self.comp)/str(g)/(name+'.csv'))
                       for g in games} for name in tables}

    def snapshot(self, tables):
        """Manifest metadata + actual required Parquet content, not row eligibility."""
        path = self.root/'manifest.json'
        if not path.is_file():
            if self.root.exists():
                raise SourceError('Snapshot directory has no published manifest')
            return None
        if self._manifest is None:
            self._manifest_hash = self.files.file(path)
            try:
                info = json.loads(path.read_text(encoding='utf-8'))
                if (info['competition_id'] != self.comp or info['schema_version'] != '1.0'
                        or not isinstance(info['tables'], dict)):
                    raise SourceError('Unexpected snapshot identity/schema')
                self._manifest = info
            except (KeyError, TypeError, json.JSONDecodeError) as exc:
                raise SourceError(f'Invalid snapshot manifest: {exc}') from exc
        result = {}
        for name in tables:
            meta = self._manifest['tables'].get(name)
            if not isinstance(meta, dict) or meta.get('file') != name+'.parquet':
                raise SourceError('Missing snapshot table metadata: '+name)
            actual = self.files.file(self.root/(name+'.parquet'))
            if actual is None:
                raise SourceError('Missing snapshot table file: '+name)
            # Current reconstruction manifests already record a SHA-256 per file.
            if meta.get('sha256') and actual != meta['sha256']:
                raise SourceError('Snapshot content does not match manifest: '+name)
            result[name] = {'sha256': actual, 'rows': meta.get('rows')}
        if self.files.file(path) != self._manifest_hash:
            raise SourceError('Snapshot manifest changed while planning')
        return {'game_ids': self._manifest.get('game_ids'), 'tables': result}
