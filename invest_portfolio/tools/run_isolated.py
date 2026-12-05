"""Prepare an isolated source/data copy without transferring credentials."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.backup import create_snapshot

PREFERENCES = {"theme", "font_family", "font_header_size", "font_value_size",
               "font_info_size", "font_topbar_size", "font_sidebar_size",
               "font_result_size", "font_button_size"}
EXCLUDED = {"data", "venv", ".venv", "__pycache__", "tests", "tools",
            ".git", "invest-portfolio"}

@dataclass(frozen=True)
class IsolatedRunManifest:
    code_root: Path
    data_dir: Path
    demo: bool

def prepare_isolated_run(source_root, source_db, target_dir, *, demo=False):
    source_root, target_dir = Path(source_root).resolve(), Path(target_dir).resolve()
    if source_root == target_dir or source_root in target_dir.parents or target_dir in source_root.parents:
        raise ValueError("Isolated target must be outside the source tree")
    if source_db is not None:
        source_db = Path(source_db).resolve()
        if target_dir == source_db.parent or target_dir in source_db.parents:
            raise ValueError("Isolated target overlaps source data")
    if demo and source_db is not None:
        raise ValueError("Demo cannot be mixed with private account data")
    if target_dir.exists():
        raise FileExistsError(target_dir)
    code_root, data_dir = target_dir/"code", target_dir/"data"
    code_root.mkdir(parents=True)
    data_dir.mkdir()
    for path in source_root.rglob("*.py"):
        relative = path.relative_to(source_root)
        if any(part in EXCLUDED for part in relative.parts):
            continue
        if not path.resolve().is_relative_to(source_root):
            raise ValueError("Source symlink escapes code root")
        dest = code_root/relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    preferences = {}
    if source_db is not None:
        create_snapshot(source_db, data_dir/"portfolio.db")
        settings_path = source_db.parent/"settings.json"
        if settings_path.exists():
            stored = json.loads(settings_path.read_text(encoding="utf-8-sig"))
            preferences = {key:value for key,value in stored.items() if key in PREFERENCES}
    preferences.update(auto_refresh_on_startup=False, auto_refresh_interval_min=0,
                       _auto_refresh_migration_version=1, backup_on_startup=False)
    (data_dir/"settings.json").write_text(json.dumps(preferences, ensure_ascii=False),encoding="utf-8")
    return IsolatedRunManifest(code_root,data_dir,demo)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root",type=Path,required=True)
    parser.add_argument("--source-db",type=Path)
    parser.add_argument("--target-dir",type=Path,required=True)
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--demo",action="store_true")
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--screenshot",type=Path)
    args=parser.parse_args(argv)
    manifest=prepare_isolated_run(args.source_root,args.source_db,args.target_dir,demo=args.demo)
    if args.smoke:
        command=[sys.executable,"-B",str(Path(__file__).with_name("smoke_gui.py")),
                 "--code-root",str(manifest.code_root),"--data-dir",str(manifest.data_dir)]
        if args.demo: command.append("--demo")
        if args.screenshot:
            if not args.demo:
                parser.error("Screenshots from private snapshots are disabled in this helper")
            command += ["--screenshot",str(args.screenshot)]
    else:
        command=[sys.executable,"-B",str(manifest.code_root/"main.py"),
                 "--data-dir",str(manifest.data_dir)]
        command.append("--offline")
    return subprocess.run(command,cwd=manifest.code_root).returncode

if __name__ == "__main__":
    raise SystemExit(main())
