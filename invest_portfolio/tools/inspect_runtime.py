"""Non-secret runtime inventory, without importing application globals."""
import importlib.metadata
import json
import platform
import sys

def inspect_runtime():
    result={"executable":sys.executable,"python":platform.python_version(),"packages":{}}
    for name in ("PyQt6","PyQt6-Qt6","PyQt6-Charts","PyQt6-Charts-Qt6","requests","pandas","openpyxl"):
        try: result["packages"][name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError: result["packages"][name]=None
    return result

if __name__ == "__main__":
    print(json.dumps(inspect_runtime(),ensure_ascii=False))
