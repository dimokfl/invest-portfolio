"""Versioned database+settings profile archives; recovery publishes a NEW folder."""
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory,NamedTemporaryFile
import zipfile

from .backup import create_snapshot,check_recovery_source,file_sha256,_publish_snapshot
from .secrets import protect_settings,unprotect_settings

FORMAT='investments-profile-v1'
LIMITS={'portfolio.db':512*1024*1024,'settings.json':4*1024*1024,'manifest.json':128*1024}


@dataclass(frozen=True)
class ProfileCheck:
    schema_version:int
    tables:int
    secrets_removed:bool
    sha256:str


def _json_bytes(value):
    return json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False).encode('utf8')


def _json_object(data):
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise ValueError('Duplicate JSON key')
            result[key]=value
        return result
    value=json.loads(data,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Invalid number')))
    if not isinstance(value,dict):raise ValueError('Profile JSON must be an object')
    return value


def _new_path(path):
    path=Path(path).expanduser().absolute()
    result=path.parent.resolve()/path.name
    if result.exists() or result.is_symlink():raise FileExistsError(result)
    return result


def _publish_profile(staging,destination):
    if os.name!='nt':raise OSError('Atomic profile-directory recovery currently requires Windows')
    os.rename(staging,destination)  # Windows refuses even an existing empty directory.


def _read_archive(archive,folder,*,without_secrets=False):
    """Write only fixed owned filenames after bounded ZIP/manifest validation."""
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        if len(names)!=3 or set(names)!=set(LIMITS):raise ValueError('Unexpected profile members')
        for info in z.infolist():
            if info.file_size>LIMITS[info.filename] or info.flag_bits & 1:
                raise ValueError('Unsupported or oversized profile member')
        manifest=_json_object(z.read('manifest.json'))
        if (manifest.get('format')!=FORMAT or not isinstance(manifest.get('files'),dict)
                or set(manifest['files'])!={'portfolio.db','settings.json'}):
            raise ValueError('Unsupported profile manifest')
        settings_bytes=None
        for name in ['portfolio.db','settings.json']:
            meta=manifest['files'][name]
            if not isinstance(meta,dict) or type(meta.get('size')) is not int or meta['size']!=z.getinfo(name).file_size:
                raise ValueError('Profile size mismatch')
            digest=hashlib.sha256();size=0
            if name=='settings.json':
                # Never stage untrusted plaintext credentials on disk.
                settings_bytes=z.read(name);size=len(settings_bytes);digest.update(settings_bytes)
            else:
                with z.open(name) as source,(folder/name).open('xb') as target:
                    for chunk in iter(lambda:source.read(1024*1024),b''):
                        size+=len(chunk)
                        if size>LIMITS[name]:raise ValueError('Profile member too large')
                        target.write(chunk);digest.update(chunk)
            if size!=meta['size'] or digest.hexdigest()!=meta.get('sha256'):
                raise ValueError('Profile digest mismatch')
    settings=_json_object(settings_bytes)
    settings=unprotect_settings(settings,without_secrets=without_secrets)
    if without_secrets:
        settings.update(auto_refresh_on_startup=False,auto_refresh_interval_min=0,enable_moex=False,enable_spbex=False,
                        profile_credentials_removed=True,_auto_refresh_migration_version=1)
    secured=protect_settings(settings)
    (folder/'settings.json').write_bytes(_json_bytes(secured))
    check=check_recovery_source(folder/'portfolio.db')
    return check


def verify_profile_backup(archive,*,without_secrets=False):
    archive=Path(archive).resolve();before=file_sha256(archive)
    with TemporaryDirectory(prefix='investments-profile-check-') as temporary:
        check=_read_archive(archive,Path(temporary),without_secrets=without_secrets)
    if file_sha256(archive)!=before:raise ValueError('Profile archive changed')
    return ProfileCheck(check.schema_version,len(check.table_counts),without_secrets,before)


def create_profile_backup(data_dir,destination):
    data_dir=Path(data_dir).resolve();destination=_new_path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    settings_path=data_dir/'settings.json'
    original=settings_path.read_bytes() if settings_path.exists() else b'{}'
    if len(original)>LIMITS['settings.json']:raise ValueError('Settings too large')
    settings=protect_settings(unprotect_settings(_json_object(original)))
    settings_bytes=_json_bytes(settings)
    if len(settings_bytes)>LIMITS['settings.json']:raise ValueError('Protected settings too large')
    temporary=None
    try:
        with TemporaryDirectory(dir=destination.parent,prefix='.profile-build-') as work:
            work=Path(work)
            create_snapshot(data_dir/'portfolio.db',work/'portfolio.db')
            check=check_recovery_source(work/'portfolio.db')
            size=(work/'portfolio.db').stat().st_size
            if size>LIMITS['portfolio.db']:raise ValueError('Database too large')
            manifest={'format':FORMAT,'created_at':datetime.now(timezone.utc).isoformat(),
                      'secrets':'windows-current-user-dpapi','files':{
                          'portfolio.db':{'size':size,'sha256':file_sha256(work/'portfolio.db')},
                          'settings.json':{'size':len(settings_bytes),'sha256':hashlib.sha256(settings_bytes).hexdigest()}}}
            with NamedTemporaryFile(dir=destination.parent,prefix='.profile-',suffix='.pending',delete=False) as stream:
                temporary=Path(stream.name)
                with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as z:
                    z.write(work/'portfolio.db','portfolio.db')
                    z.writestr('settings.json',settings_bytes);z.writestr('manifest.json',_json_bytes(manifest))
                stream.flush();os.fsync(stream.fileno())
            if (settings_path.read_bytes() if settings_path.exists() else b'{}')!=original:
                raise ValueError('Settings changed during profile backup; close writers')
            verified=verify_profile_backup(temporary)
            _publish_snapshot(temporary,destination)
            return ProfileCheck(check.schema_version,len(check.table_counts),False,verified.sha256)
    finally:
        if temporary is not None:
            try:temporary.unlink(missing_ok=True)
            except OSError:pass


def restore_profile_backup(archive,destination,*,without_secrets=False):
    archive=Path(archive).resolve();destination=_new_path(destination)
    before=file_sha256(archive);destination.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=destination.parent,prefix='.profile-restore-') as temporary:
        work=Path(temporary);staging=work/'profile';staging.mkdir()
        check=_read_archive(archive,staging,without_secrets=without_secrets)
        for name in ['portfolio.db','settings.json']:
            with (staging/name).open('r+b') as stream:stream.flush();os.fsync(stream.fileno())
        if file_sha256(archive)!=before:raise ValueError('Profile archive changed during recovery')
        _publish_profile(staging,destination)
    return ProfileCheck(check.schema_version,len(check.table_counts),without_secrets,before)
