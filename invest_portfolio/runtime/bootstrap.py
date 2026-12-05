"""Compose services explicitly; never initialize storage during import."""
from dataclasses import dataclass
from datetime import datetime, timezone
from .config import RuntimeConfig
from .backup import create_snapshot, verify_snapshot
from .profile_backup import create_profile_backup

class SystemClock:
    def now(self):
        return datetime.now(timezone.utc)

class OfflineMarketDataService:
    def refresh_market_prices(self):
        from services.http_client import OfflineModeError
        raise OfflineModeError("Сетевые обновления отключены для этого запуска")

class ProviderFactory:
    def __init__(self, database, *, offline):
        self.database = database
        self.offline = offline

    def market_service(self):
        if self.offline:
            return OfflineMarketDataService()
        from services.market_data import MarketDataService
        return MarketDataService(database=self.database)

@dataclass
class AppContext:
    config: RuntimeConfig
    db: object
    settings: object
    clock: SystemClock
    provider_factory: ProviderFactory

_context = None

def get_context() -> AppContext:
    if _context is None:
        raise RuntimeError("Application runtime is not configured")
    return _context

def build_context(config: RuntimeConfig) -> AppContext:
    from database import Database, bind_database
    from settings import Settings, bind_settings
    from services.http_client import set_network_enabled, configure_http_client
    global _context
    disabled = config.offline or config.read_only
    settings = Settings(config.settings_path, read_only=config.read_only)
    settings.load()  # read only; no automatic persistence
    if disabled:
        settings.set_runtime_overrides({
            "auto_refresh_on_startup": False,
            "auto_refresh_interval_min": 0,
            "enable_moex": False,
        })
    database = Database(config.db_path, read_only=config.read_only)
    context = AppContext(config, database, settings, SystemClock(),
                         ProviderFactory(database, offline=disabled))
    bind_database(database)
    bind_settings(settings)
    configure_http_client(timeout_sec=settings.get("api_timeout_sec", 10))
    set_network_enabled(not disabled)
    _context = context
    return context


def initialize_context(context: AppContext):
    """Back up and validate existing storage before any schema change."""
    config = context.config
    if config.read_only:
        context.db.validate_schema()
        return context
    latest = None
    latest_profile = None
    if config.db_path.exists():
        context.db.validate_schema()
        from persistence.migrations import MigrationRunner
        with context.db.connect() as conn:
            version = MigrationRunner([]).current_version(conn)
        needs_migration = version < 1
        if needs_migration or context.settings.get('backup_on_startup', True):
            stamp = context.clock.now().strftime('%Y%m%d_%H%M%S_%f')
            latest = config.backup_dir / f'portfolio_{stamp}.db'
            create_snapshot(config.db_path, latest)
            verify_snapshot(latest)
            latest_profile = config.backup_dir / f'profile_{stamp}.ipprofile'
            create_profile_backup(config.data_dir, latest_profile)
    context.db.initialize_schema()
    context.settings.save()
    if latest is not None:
        import re
        try:
            keep = max(1, int(context.settings.get('backup_keep_count', 10)))
        except (TypeError, ValueError, OverflowError):
            keep = 10
        # Only prune names produced by this runtime; keep manually named backups.
        candidates = sorted(p for p in config.backup_dir.glob('portfolio_*.db')
                            if re.fullmatch(r'portfolio_[0-9]{8}_[0-9]{6}_[0-9]{6}\.db', p.name)
                            and p.is_file() and not p.is_symlink())
        for old in candidates[:-keep]:
            if old != latest:
                try:
                    old.unlink()
                except OSError:
                    pass  # Failure to prune cannot invalidate a successful backup.
        profiles = sorted(p for p in config.backup_dir.glob('profile_*.ipprofile')
                          if re.fullmatch(r'profile_[0-9]{8}_[0-9]{6}_[0-9]{6}\.ipprofile', p.name)
                          and p.is_file() and not p.is_symlink())
        for old in profiles[:-keep]:
            if old == latest_profile:
                continue
            try:
                old.unlink()
            except OSError:
                pass
    return context
