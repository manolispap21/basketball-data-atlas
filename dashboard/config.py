"""Local-only dashboard configuration, independent of Dash."""
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = PROJECT_ROOT / 'data'


@dataclass(frozen=True)
class DashboardConfig:
    data_dir: Path = DEFAULT_DATA_DIR
    enable_updates: bool = False

    def __post_init__(self):
        object.__setattr__(self, 'data_dir', Path(self.data_dir).resolve())
