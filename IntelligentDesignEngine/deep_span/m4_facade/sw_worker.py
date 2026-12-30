"""Dedicated STA worker. No application or COM access at import time."""
from __future__ import annotations

import json
from pathlib import Path
import sys


def main():
    request = json.load(sys.stdin)
    if request.get("confirm_live_cad") is not True or request.get("engineering_release") is not False:
        raise PermissionError("private launch was not confirmed")
    # The dedicated CAD interpreter does not carry the scientific Python stack.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from m4_cad_sw import builder
    from native_package import SurveyBundle
    from m4_cad_sw.com_driver import SolidWorks2018ComBackend
    from m4_cad_sw.schema import SW_PYTHON
    from m4_cad_sw.session import check_idle, exclusive_session, lock_temp, wait_stopped

    if Path(sys.executable).resolve() != Path(SW_PYTHON).resolve():
        raise PermissionError("dedicated CAD interpreter required")
    lock_temp()
    bundle = SurveyBundle(Path(request["folder"]))
    if (not bundle.reference or bundle.package["sha256"] != request["package_sha256"]
            or not bundle.folder.parent.name.startswith("m4_")):
        raise ValueError("unverified dual assembly input")

    def log(event, **fields):
        with (bundle.folder / "worker.jsonl").open("a", encoding="utf8") as stream:
            print(json.dumps(dict(event=event, **fields), default=str, ensure_ascii=False), file=stream)

    with exclusive_session():
        check_idle()
        driver = SolidWorks2018ComBackend(launch_if_closed=True, log=log)
        try:
            driver.ensure_session()
            builder.build_parts(driver, bundle, bundle.part_keys(bundle.nodes))
            for node in bundle.nodes:
                builder.build_module(driver, bundle, node)
        finally:
            driver.shutdown()
            if driver.process and not wait_stopped(driver.process.pid, 90):
                raise RuntimeError("private CAD process has not exited")


if __name__ == "__main__":
    main()
