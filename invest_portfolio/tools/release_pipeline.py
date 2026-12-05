"""Offline readiness checks and allowlisted source kit. No profile is an input."""
import argparse
import ast
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path,PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

DIRS={'ui','features','runtime','services','persistence','shared','tools'}
TOP_PY={'main.py','database.py','settings.py'}
TEXT={'assets/reviewed-logos/alrs.png','assets/reviewed-logos/astr.png','assets/reviewed-logos/sber.png','assets/reviewed-logos/chmf.png','assets/reviewed-logos/rosn.png','assets/reviewed-logos/irao.png','assets/reviewed-logos/posi.png','assets/reviewed-logos/sofl.png','assets/reviewed-logos/phor.png','assets/reviewed-logos/nvtk.png','assets/reviewed-logos/mtss.png','assets/reviewed-logos/lkoh.png','assets/reviewed-logos/moex.png','assets/reviewed-logos/lqdt.png','assets/reviewed-issuer-art.json','assets/reviewed-logos/ozon.png','assets/reviewed-logos/spbe.png','assets/reviewed-logos/magn.png','assets/reviewed-logos/sngs.png','assets/reviewed-logos/reni.png','assets/issuer-directory-seed.json','assets/official-issuer-logos.json','requirements.txt','constraints-windows.txt','requirements-windows.lock','.python-version',
      'requirements-windows.hashed.lock','tools/Runtime.ps1','release-files.json','Setup.ps1','Start.ps1','Launch.cmd','RELEASE_README.md'}
TEXT.add('features/portfolio/_cash40/PROVENANCE.json')
TEXT.add('assets/investments.ico')
TEXT.update({'assets/archive-leather.png','assets/archive-materials.png','assets/archive-paper.png'})
TEXT.update(f'assets/archive-portfolio/{mode}-{kind}.png'
            for mode in ('light', 'dark')
            for kind in ('button-grain', 'continuous-spine', 'leaf', 'leather', 'pin', 'rail', 'tab-hide'))
PRIVATE={'data','venv','.venv','.git','__pycache__','tests','invest-portfolio','backups'}
MAX_BYTES=32*1024*1024
UNIT_MODULES=('test_companion_release','test_managed_broker','test_companion_holdings','test_companion_calendar','test_companion_reports','test_report_catalog','test_issuer_directory','test_logo_metadata','test_company_logos','test_branding_ui','test_horizon_family','test_fixed_inspector','test_account_summary','test_accounts_ui','test_portfolio_density','test_bond_redemption','test_remaining_bonds','test_public_bond_reference','test_bond_recovery','test_shared_receipts','test_horizon','test_income_polish','test_fx_income','test_fx_workspace','test_monitoring_navigation','test_account_block_visibility','test_derivative_reconciliation','test_derivative_history','test_option_history','test_responsive_portfolio','test_portfolio_recovery','test_compact_portfolio','test_release_pipeline','test_startup_probe','test_runtime_setup','test_money','test_periods','test_runtime','test_migrations',
 'test_backup','test_backup_recovery','test_profile_backup','test_promotion','test_isolated_launcher',
 'test_income_models','test_income_repository','test_income_reconciliation','test_income_forecast',
 'test_published_coupon_cache','test_forecast_coverage','test_mover_names')


def safe_relative(name):
    if not isinstance(name,str) or not name or '\\' in name or ':' in name:raise ValueError('Unsafe source name')
    parts=name.split('/')
    if any(p in ('','..','.') or p.rstrip(' .')!=p for p in parts):raise ValueError('Unsafe path component')
    if any(p.lower() in PRIVATE or p.startswith('.') and p!='.python-version' for p in parts):raise ValueError('Private path')
    reserved={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
    if any(p.split('.')[0].upper() in reserved or any(c in p for c in '<>"|?*') for p in parts):raise ValueError('Windows special name')
    path=PurePosixPath(name)
    if name in TEXT or name in TOP_PY:return path
    if len(parts)>1 and parts[0] in DIRS and path.suffix=='.py':return path
    raise ValueError('Not an allowlisted source type')


def source_inventory(root,paths):
    root=Path(root).resolve();result={};folded=set();size=0
    if not paths or len(paths)>1000:raise ValueError('Invalid source count')
    for name in sorted(paths):
        relative=safe_relative(name)
        if name.casefold() in folded:raise ValueError('Duplicate source name')
        folded.add(name.casefold());path=root.joinpath(*relative.parts)
        for part in (path,*path.parents):
            if part==root:break
            if part.is_symlink() or getattr(part,'is_junction',lambda:False)():raise ValueError('Source links not accepted')
        if not path.resolve().is_relative_to(root):raise ValueError('Source escape')
        data=path.read_bytes();size+=len(data)
        if size>MAX_BYTES:raise ValueError('Source kit too large')
        result[name]=data
    return result


def import_gaps(root,paths):
    root=Path(root).resolve();listed=set(paths);gaps=set()
    local={p[:-3] for p in TOP_PY}|DIRS
    def inspect(module,origin):
        if not module or module.split('.')[0] not in local:return
        file=module.replace('.','/')+'.py';package=module.replace('.','/')+'/__init__.py'
        for candidate in (file,package):
            if (root/candidate).is_file() and candidate not in listed:gaps.add(origin+': '+candidate)
        if not (root/file).is_file() and not (root/module.replace('.','/')).is_dir():gaps.add(origin+': missing '+module)
    for name in paths:
        if not name.endswith('.py'):continue
        tree=ast.parse((root/name).read_text(encoding='utf-8-sig'),filename=name)
        parts=PurePosixPath(name).with_suffix('').parts
        package=list(parts[:-1])
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                for alias in node.names:inspect(alias.name,name)
            elif isinstance(node,ast.ImportFrom):
                prefix=package[:len(package)-node.level+1] if node.level else []
                module='.'.join([*prefix,*((node.module or '').split('.') if node.module else [])])
                inspect(module,name)
                for alias in node.names:
                    child=module+'.'+alias.name
                    if (root/(child.replace('.','/')+'.py')).is_file():inspect(child,name)
    return sorted(gaps)


def git_snapshot(root,paths,revision):
    """Freeze final kit bytes from a recorded commit, never from a moving worktree."""
    root=Path(root).resolve()
    env = os.environ.copy()
    top=Path(subprocess.run(['git','rev-parse','--show-toplevel'],cwd=root,env=env,check=True,capture_output=True,text=True).stdout.strip()).resolve()
    relative=root.relative_to(top);prefix=relative.as_posix()+'/' if relative.parts else ''
    result={}
    for name in paths:
        safe_relative(name)
        result[name]=subprocess.run(['git','show',revision+':'+prefix+name],cwd=top,env=env,check=True,capture_output=True).stdout
    return result


def build_archive(root,output,paths,metadata=None):
    root=Path(root).resolve();output=Path(output).resolve()
    if output.exists():raise FileExistsError(output)
    if output.is_relative_to(root):raise ValueError('Archive must be outside source')
    content=source_inventory(root,paths)
    gaps=import_gaps(root,paths)
    if gaps:raise ValueError('Incomplete source imports: '+', '.join(gaps[:8]))
    manifest={'schema':1,'files':{name:hashlib.sha256(data).hexdigest() for name,data in content.items()},'metadata':metadata or {}}
    content['release-manifest.json']=json.dumps(manifest,sort_keys=True,ensure_ascii=False,indent=2).encode('utf8')
    output.parent.mkdir(parents=True,exist_ok=True)
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent,prefix='.release-',suffix='.zip',delete=False) as stream:temporary=Path(stream.name)
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
            for name,data in sorted(content.items()):
                info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.create_system=3
                info.external_attr=(stat.S_IFREG|0o644)<<16;info.compress_type=zipfile.ZIP_DEFLATED
                archive.writestr(info,data,compresslevel=9)
        verify_archive(temporary)
        # Publish without replacing an existing destination, even under a race.
        if os.name=='nt':os.rename(temporary,output)
        else:os.link(temporary,output)
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
    return {'files':len(paths),'sha256':hashlib.sha256(output.read_bytes()).hexdigest()}


def verify_archive(path):
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist();names=[i.filename for i in entries]
        if len(names)>1001 or len(set(n.casefold() for n in names))!=len(names):raise ValueError('Duplicate/archive count')
        if sum(i.file_size for i in entries)>MAX_BYTES:raise ValueError('Archive size limit')
        for entry in entries:
            if entry.flag_bits&1 or stat.S_ISLNK(entry.external_attr>>16):raise ValueError('Encrypted/link member')
            if entry.filename!='release-manifest.json':safe_relative(entry.filename)
        manifest=json.loads(archive.read('release-manifest.json'))
        if manifest.get('schema')!=1 or not isinstance(manifest.get('files'),dict):raise ValueError('Invalid manifest')
        if set(names)!=set(manifest['files'])|{'release-manifest.json'}:raise ValueError('Unlisted/missing member')
        for name,digest in manifest['files'].items():
            safe_relative(name)
            if hashlib.sha256(archive.read(name)).hexdigest()!=digest:raise ValueError('Member hash mismatch: '+name)
    return {'files':len(manifest['files']),'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest()}


def check_source(root):
    policy=json.loads((root/'release-files.json').read_text(encoding='utf8'))
    if policy.get('schema')!=1:raise ValueError('Unknown release policy')
    paths=policy['files'];content=source_inventory(root,paths)
    for name,data in content.items():
        if name.endswith('.py'):compile(data,name,'exec')
    gaps=import_gaps(root,paths)
    if gaps:raise ValueError('Import closure incomplete: '+', '.join(gaps[:10]))
    required=(root/'.python-version').read_text().strip()
    if platform.python_version()!=required:raise ValueError('Required Python '+required)
    versions={}
    for line in (root/'requirements-windows.lock').read_text().splitlines():
        if not line.strip() or line.startswith('#'):continue
        name,version=line.strip().split('==')
        installed=importlib.metadata.version(name);versions[name]=installed
        if installed!=version:raise ValueError('Runtime version mismatch: '+name)
    return paths,{'source_files':len(paths),'python':required,'packages':versions}


def _child(command,cwd,env,log_root,name,timeout=300):
    result=subprocess.run(command,cwd=cwd,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=timeout)
    (log_root/(name+'.stdout.log')).write_text(result.stdout,encoding='utf8')
    (log_root/(name+'.stderr.log')).write_text(result.stderr,encoding='utf8')
    if result.returncode:raise RuntimeError(name+' failed; see isolated logs')
    return result


def run_pipeline(root,tests_root,output,candidate=False):
    root=Path(root).resolve();tests_root=Path(tests_root).resolve();output=Path(output).resolve()
    if output.exists():raise FileExistsError(output)
    if output.is_relative_to(root):raise ValueError('Output overlaps source')
    output.mkdir(parents=True)
    report={'status':'running','stages':{}}
    try:
        paths,report['stages']['source']=check_source(root)
        revision='unknown';missing=[];dirty=True
        git_root=subprocess.run(['git','rev-parse','--show-toplevel'],cwd=root,capture_output=True,text=True,check=True).stdout.strip()
        relative=root.relative_to(Path(git_root).resolve());prefix=relative.as_posix()+'/' if relative.parts else ''
        tracked=set(subprocess.run(['git','ls-files','-z'],cwd=git_root,capture_output=True,text=True,check=True).stdout.split('\0'))
        missing=[p for p in paths if prefix+p not in tracked]
        dirty=bool(subprocess.run(['git','diff','HEAD','--name-only','--',prefix],cwd=git_root,capture_output=True,text=True,check=True).stdout.strip())
        revision=subprocess.run(['git','rev-parse','HEAD'],cwd=git_root,capture_output=True,text=True,check=True).stdout.strip()
        if (missing or dirty) and not candidate:raise ValueError('Commit source before final kit, or explicitly use --candidate')
        report['candidate']=bool(candidate or missing or dirty);report['revision']=revision
        frozen=source_inventory(root,paths) if report['candidate'] else git_snapshot(root,paths,revision)
        with tempfile.TemporaryDirectory(prefix='investments-readiness-') as temporary:
            stage=Path(temporary);code=stage/'code';code.mkdir();tests=stage/'tests';tests.mkdir()
            for name,data in frozen.items():
                dest=code/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
            frozen_paths,_=check_source(code)
            if set(frozen_paths)!=set(paths):raise ValueError('Release policy differs from captured revision')
            for file in tests_root.glob('*.py'):
                if file.is_symlink():raise ValueError('Test symlink')
                shutil.copyfile(file,tests/file.name)
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8',QT_QPA_PLATFORM='offscreen',
                     INVESTMENTS_CODE_ROOT=str(code),INVESTMENTS_DATA_DIR=str(stage/'unused-profile'),PYTHONPATH=os.pathsep.join((str(code),str(stage),str(tests))))
            result=_child([sys.executable,'-B','-m','unittest',*[f'tests.{name}' for name in UNIT_MODULES],'-v'],code,env,output,'unit')
            count=re.search(r'Ran (\d+) tests?',result.stderr)
            report['stages']['unit']={'passed':True,'count':int(count.group(1)) if count else None}
            for mode in ('original','monitor'):
                _child([sys.executable,'-B','-m','tools.runtime_probe','--mode',mode],code,env,output,'probe-'+mode,90)
            report['stages']['startup']={'original':True,'monitor':True,'data':'synthetic temporary profile','network':'offline'}
            artifact=output/'InvestFolio-source.zip'
            report['stages']['archive']=build_archive(code,artifact,paths,{'revision':revision,'candidate':report['candidate'],'python':platform.python_version()})
            verify_archive(artifact)
            unpack=stage/'unpacked';unpack.mkdir()
            with zipfile.ZipFile(artifact) as archive:archive.extractall(unpack)
            # Check the actual artifact contents, rather than reusing the source tree.
            check_source(unpack)
            env['INVESTMENTS_CODE_ROOT']=str(unpack);env['PYTHONPATH']=str(unpack)
            for mode in ('original','monitor'):
                _child([sys.executable,'-B','-m','tools.runtime_probe','--mode',mode],unpack,env,output,'artifact-'+mode,90)
            report['stages']['artifact_startup']={'original':True,'monitor':True}
            report['status']='passed'
    except Exception as error:
        report['status']='failed';report['error']=type(error).__name__+': '+str(error)
        raise
    finally:(output/'readiness.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    check=sub.add_parser('check');check.add_argument('--source-root',type=Path,required=True)
    run=sub.add_parser('run');run.add_argument('--source-root',type=Path,required=True);run.add_argument('--tests-root',type=Path,required=True)
    run.add_argument('--output-dir',type=Path,required=True);run.add_argument('--candidate',action='store_true')
    verify=sub.add_parser('verify');verify.add_argument('archive',type=Path)
    args=parser.parse_args(argv)
    try:
        if args.command=='check':result=check_source(args.source_root.resolve())[1]
        elif args.command=='verify':result=verify_archive(args.archive)
        else:result=run_pipeline(args.source_root,args.tests_root,args.output_dir,args.candidate)
        print(json.dumps(result,ensure_ascii=False));return 0
    except Exception as error:
        print(type(error).__name__+': '+str(error),file=sys.stderr);return 1


if __name__=='__main__':raise SystemExit(main())
