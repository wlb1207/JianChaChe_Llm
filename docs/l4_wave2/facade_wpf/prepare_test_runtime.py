"""Optional local test bootstrap. Does not install into the solver venv or the OS."""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[3]
BUILD = ROOT / "LlmWpfPrototype/.build_out"
TEST = BUILD / "pytest"
WASM = BUILD / "wasm"
RUNTIME = WASM / "node_modules/pyodide"
PYODIDE = "0.27.7"
TOOLS = {"pytest": "9.2.0", "pluggy": "1.7.0", "pygments": "2.21.1", "colorama": "0.4.6",
         "packaging": "26.4", "iniconfig": "2.3.1"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", help="fetch missing project-local test dependencies")
    parser.add_argument("--pip-python", type=Path, default=Path(r"E:\python3.12.0\python.exe"))
    args = parser.parse_args()
    for folder in (BUILD, BUILD / "temp", BUILD / "npm-cache", TEST, WASM, RUNTIME):
        if folder.resolve() != folder or folder.drive.upper() != "E:":
            raise RuntimeError("Test files must be on the local E: volume")
    temp = BUILD / "temp"
    temp.mkdir(exist_ok=True, parents=True)
    for key in ("TMP", "TEMP", "TMPDIR", "PIP_CACHE_DIR", "XDG_CACHE_HOME"):
        os.environ[key] = str(temp)
    os.environ.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONUTF8="1",
                      PIP_DISABLE_PIP_VERSION_CHECK="1", npm_config_cache=str(BUILD / "npm-cache"))
    npm = shutil.which("npm.cmd")
    if not npm or not shutil.which("node"):
        raise RuntimeError("Node.js with npm is required for the isolated delivery test module")
    if args.install and not TEST.exists():
        subprocess.run([str(args.pip_python), "-B", "-m", "pip", "install", "--no-compile", "--no-cache-dir",
                        "--only-binary=:all:", "--target", str(TEST),
                        *(f"{key}=={version}" for key, version in TOOLS.items())], check=True)
    installed = {d.metadata["Name"].lower(): d.version for d in importlib.metadata.distributions(path=[str(TEST)])}
    if not all(installed.get(key) == version for key, version in TOOLS.items()):
        raise RuntimeError("Missing or mismatched local pytest tools. Run --install in a fresh build directory.")
    if args.install and not RUNTIME.exists():
        WASM.mkdir(parents=True, exist_ok=True)
        subprocess.run([npm, "install", "--prefix", str(WASM), "--no-audit", "--no-fund", "--ignore-scripts",
                        "--no-package-lock", "--save-exact", f"pyodide@{PYODIDE}"], check=True)
    if json.loads((RUNTIME / "package.json").read_bytes())["version"] != PYODIDE:
        raise RuntimeError("Unexpected Pyodide version")
    packages = json.loads((RUNTIME / "pyodide-lock.json").read_bytes())["packages"]
    verified = set()

    def fetch(name):
        if name in verified:
            return
        spec = packages[name.replace("_", "-")]
        for dep in spec["depends"]:
            fetch(dep)
        file = RUNTIME / spec["file_name"]
        if file.resolve().parent != RUNTIME:
            raise ValueError("unexpected wheel path")
        if args.install and not file.is_file():
            with urlopen(f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE}/full/{file.name}", timeout=60) as response:
                data = response.read()
            if sha256(data).hexdigest() != spec["sha256"]:
                raise ValueError("wheel identity mismatch")
            with file.open("xb") as out:
                out.write(data)
        if sha256(file.read_bytes()).hexdigest() != spec["sha256"]:
            raise ValueError("wheel identity mismatch")
        verified.add(name)

    for name in ("numpy", "scipy", "jsonschema"):
        fetch(name)
    print(json.dumps(dict(tools=TOOLS, pyodide=PYODIDE, checked_packages=sorted(verified),
                          engineering_release=False), indent=2))


if __name__ == "__main__":
    main()
