"""Installed Companion profile, with the old ledger outside the broker data path."""
from pathlib import Path

from .backup import create_snapshot


def prepare_broker_profile(profile):
    """Keep a recoverable legacy copy and give shared widgets an empty schema."""
    from database import Database
    from settings import Settings

    profile = Path(profile)
    profile.mkdir(parents=True, exist_ok=True)
    original = profile / 'portfolio.db'
    legacy = profile / 'Legacy' / 'portfolio.db'
    if original.is_file() and not legacy.exists():
        legacy.parent.mkdir(exist_ok=True)
        create_snapshot(original, legacy)
    compatibility = profile / 'Compatibility' / 'portfolio.db'
    compatibility.parent.mkdir(exist_ok=True)
    if not compatibility.is_file():
        Database(compatibility).initialize_schema()
    settings_path = profile / 'settings.json'
    if not settings_path.is_file():
        Settings(settings_path).save()
    return compatibility
