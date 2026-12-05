"""Run lightweight tests against a specified target source tree."""
import argparse
import os
from pathlib import Path
import sys
import unittest

def configure_target(code_root,tests_root):
    code_root,tests_root=Path(code_root).resolve(),Path(tests_root).resolve()
    for path in (str(tests_root.parent),str(code_root)):
        if path in sys.path: sys.path.remove(path)
        sys.path.insert(0,path)
    return code_root

def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--code-root",type=Path,required=True)
    parser.add_argument("--tests-root",type=Path,required=True)
    args=parser.parse_args(argv)
    root=configure_target(args.code_root,args.tests_root)
    os.environ["INVESTMENTS_CODE_ROOT"]=str(root)
    # Source location assertions are part of the verification, not inferred from cwd.
    import main as entry, database, settings
    for module in (entry,database,settings):
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise RuntimeError("Verification imported the wrong application copy")
    suite=unittest.defaultTestLoader.discover(str(args.tests_root),top_level_dir=str(args.tests_root.parent))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    for name,module in list(sys.modules.items()):
        if name.split(".")[0] in {"runtime","persistence","shared","database","settings","services"}:
            path=getattr(module,"__file__",None)
            if path and not Path(path).resolve().is_relative_to(root):
                raise RuntimeError("Mixed application copies during verification")
    return 0 if result.wasSuccessful() else 1

if __name__=="__main__":
    raise SystemExit(main())
