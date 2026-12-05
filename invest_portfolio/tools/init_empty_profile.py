"""Create only a new external profile. Existing directories are never changed."""
import argparse
from pathlib import Path
import tempfile


def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--data-dir',type=Path,required=True);args=parser.parse_args(argv)
    target=args.data_dir.resolve();code=Path(__file__).resolve().parents[1]
    if target.exists():raise FileExistsError('Profile destination already exists')
    if target.is_relative_to(code):raise ValueError('Profile must be outside source directory')
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.new-profile-',dir=target.parent) as temporary:
        from runtime.config import RuntimeConfig
        from runtime.bootstrap import build_context,initialize_context
        staged=Path(temporary)/'profile'
        initialize_context(build_context(RuntimeConfig(staged,offline=True)))
        staged.rename(target)
    print('New empty offline profile created')
    return 0


if __name__=='__main__':raise SystemExit(main())
