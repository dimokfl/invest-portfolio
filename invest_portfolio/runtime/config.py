"""Paths and execution policy, with no filesystem writes."""
import argparse
from dataclasses import dataclass
from pathlib import Path
import os
import sys
from typing import Mapping, Sequence

@dataclass(frozen=True)
class RuntimeConfig:
    data_dir: Path
    offline: bool = False
    read_only: bool = False
    timezone: str = "Europe/Astrakhan"
    ledger_path: Path | None = None

    def __post_init__(self):
        object.__setattr__(self, "data_dir", Path(self.data_dir).expanduser().resolve())

    @property
    def db_path(self):
        return self.ledger_path or self.data_dir / "portfolio.db"

    @property
    def settings_path(self):
        return self.data_dir / "settings.json"

    @property
    def backup_dir(self):
        return self.data_dir / "backups"

def parse_runtime_args(argv: Sequence[str] | None = None,
                       env: Mapping[str, str] | None = None) -> RuntimeConfig:
    env = os.environ if env is None else env
    default_dir = (Path(sys.executable).parent / "data" if getattr(sys, "frozen", False)
                   else Path(__file__).resolve().parents[1] / "data")
    parser = argparse.ArgumentParser(description="Мониторинг инвестиционного портфеля")
    parser.add_argument("--data-dir", default=env.get("INVESTMENTS_DATA_DIR") or default_dir,
                        help="Папка базы, настроек и резервных копий")
    parser.add_argument("--offline", action="store_true", help="Запретить сетевые запросы")
    parser.add_argument("--read-only", action="store_true", help="Открыть данные без записи")
    parser.add_argument("--timezone", default=env.get("INVESTMENTS_TIMEZONE", "Europe/Astrakhan"))
    args = parser.parse_args(argv)
    return RuntimeConfig(Path(args.data_dir), args.offline, args.read_only, args.timezone)
