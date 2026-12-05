"""Hash-checked, explicit source promotion; data and environments are protected."""
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import tempfile

PROTECTED={"data","venv",".venv",".git","__pycache__","invest-portfolio"}
TEXT_ALLOWLIST={"requirements.txt","constraints-windows.txt"}

@dataclass(frozen=True)
class Entry:
    relative_path: str
    source_hash: str
    before_hash: str | None

@dataclass(frozen=True)
class PromotionManifest:
    source_root: Path
    target_root: Path
    entries: tuple

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None

def safe_path(root,relative):
    relative=Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Only safe relative source paths are accepted")
    if any(p.lower() in PROTECTED or "archive" in p.lower() for p in relative.parts):
        raise ValueError("Protected runtime/data path")
    if relative.suffix.lower()!=".py" and relative.as_posix() not in TEXT_ALLOWLIST:
        raise ValueError("Only explicit code and dependency files can be promoted")
    path=root/relative
    if not path.resolve().is_relative_to(root):
        raise ValueError("Path escapes source root")
    if any(p.is_symlink() for p in (path,*path.parents) if p!=root and p.is_relative_to(root)):
        raise ValueError("Symlink promotion is not supported")
    return path

def build_manifest(dev,runtime,files):
    dev,runtime=Path(dev).resolve(),Path(runtime).resolve()
    if dev==runtime or dev in runtime.parents or runtime in dev.parents:
        raise ValueError("Separate source and runtime trees are required")
    entries=[]
    for relative in files:
        src=safe_path(dev,relative); dst=safe_path(runtime,relative)
        if not src.is_file(): raise FileNotFoundError(src)
        entries.append(Entry(Path(relative).as_posix(),digest(src),digest(dst)))
    if len({e.relative_path for e in entries})!=len(entries):
        raise ValueError("Duplicate promotion entry")
    return PromotionManifest(dev,runtime,tuple(entries))

def _replace_bytes(dst, content, *, expected_hash):
    dst.parent.mkdir(parents=True,exist_ok=True)
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as stream:
            temporary=Path(stream.name)
            stream.write(content)
        if digest(dst)!=expected_hash:
            raise ValueError("Target changed before replacement")
        temporary.replace(dst)
    finally:
        if temporary is not None: temporary.unlink(missing_ok=True)


def apply_manifest(manifest,*,backup_dir,dry_run=True):
    backup_dir=Path(backup_dir).resolve()
    if backup_dir.is_relative_to(manifest.source_root) or backup_dir.is_relative_to(manifest.target_root):
        raise ValueError("Code backup must be outside both application trees")
    staged=[]
    for entry in manifest.entries:
        src=safe_path(manifest.source_root,entry.relative_path)
        dst=safe_path(manifest.target_root,entry.relative_path)
        content=src.read_bytes()
        previous=dst.read_bytes() if dst.is_file() else None
        content_hash=hashlib.sha256(content).hexdigest()
        previous_hash=hashlib.sha256(previous).hexdigest() if previous is not None else None
        if content_hash!=entry.source_hash or previous_hash!=entry.before_hash:
            raise ValueError("Source or target changed since manifest creation")
        staged.append((entry,dst,content,previous))
    if dry_run: return tuple(e.relative_path for e in manifest.entries)
    if backup_dir.exists(): raise FileExistsError(backup_dir)
    backup_dir.mkdir(parents=True)
    manifest_json={"source_root":str(manifest.source_root),"target_root":str(manifest.target_root),
                   "entries":[asdict(e) for e in manifest.entries]}
    (backup_dir/"manifest.json").write_text(json.dumps(manifest_json,indent=2),encoding="utf-8")
    for entry,dst,content,previous in staged:
        if previous is not None:
            old=backup_dir/entry.relative_path
            old.parent.mkdir(parents=True,exist_ok=True)
            old.write_bytes(previous)
    changed=[]
    try:
        for entry,dst,content,previous in staged:
            safe_path(manifest.target_root,entry.relative_path)
            _replace_bytes(dst,content,expected_hash=entry.before_hash)
            changed.append((entry,dst,previous))
            if digest(dst)!=entry.source_hash:
                raise ValueError("Promoted source checksum mismatch")
    except BaseException as error:
        rollback_errors=[]
        for entry,dst,previous in reversed(changed):
            try:
                safe_path(manifest.target_root,entry.relative_path)
                if digest(dst)!=entry.source_hash:
                    raise ValueError("Concurrent target edit; restore manually from backup")
                if previous is None:
                    dst.unlink()
                else:
                    _replace_bytes(dst,previous,expected_hash=entry.source_hash)
            except Exception as rollback_error:
                rollback_errors.append(f"{entry.relative_path}: {rollback_error}")
        if rollback_errors:
            raise RuntimeError("Rollback incomplete; backups: "+str(backup_dir)+"; "+"; ".join(rollback_errors)) from error
        raise
    return tuple(e.relative_path for e in manifest.entries)
