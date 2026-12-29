"""Single-run entry point imported only in the CAD interpreter. No scientific dependencies."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import traceback

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from m4_cad_sw.com_driver import SolidWorks2018ComBackend, build_and_audit_assembly
    from m4_cad_sw.schema import DEFAULT_EXPORTS_DIR, SW_PYTHON, SwAssemblyManifest, cad_path, canonical_json
    from m4_cad_sw.session import lock_temp


def main(path):
    lock_temp()
    if Path(sys.executable).resolve() != Path(SW_PYTHON).resolve():
        raise RuntimeError("Wrong worker interpreter")
    manifest = SwAssemblyManifest.from_json(cad_path(path, DEFAULT_EXPORTS_DIR, ".json").read_text("utf-8"))
    folder = path.parent
    start = time.monotonic()

    def log(event, **fields):
        line = dict(event=event, elapsed=round(time.monotonic()-start, 4),
                    worker_pid=os.getpid(), **fields)
        with (folder / "events.jsonl").open("a", encoding="utf-8") as output:
            print(json.dumps(line, ensure_ascii=False), file=output, flush=True)
        if event in {"launch", "connected", "new_assembly", "assembly_save", "export_step", "reopen",
                     "assembly_mass", "interference_result", "exit", "failure", "position"} or (
                event == "build_part" and (fields["index"]-1) % 10 == 0):
            print(line, flush=True)

    driver = SolidWorks2018ComBackend(launch_if_closed=True, log=log, screenshots=True)
    outcome = {"engineering_release": False, "manifest_sha256": manifest.manifest_sha256}
    try:
        try:
            audit = build_and_audit_assembly(manifest, driver, mass_tolerance_rel=.02, bounds_tolerance_mm=.05)
            outcome["audit"] = audit.to_dict()
        finally:
            driver.shutdown()
    except Exception as exc:
        project = str(Path(__file__).resolve().parents[3])
        message = f"{type(exc).__name__}: {exc}".replace(project, "<workspace>")
        log("failure", message=message)
        outcome.update(error=message, traceback=traceback.format_exc().replace(project, "<workspace>"),
                       timed_out=isinstance(exc, TimeoutError), partial=driver.details)
    outcome["worker_seconds"] = time.monotonic()-start
    (folder/"readback.json").write_text(canonical_json(outcome)+"\n", encoding="utf-8")
    return int("error" in outcome)


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
