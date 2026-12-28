"""Stage T2 m2_vision publication and blind visual audit package.

The package is intentionally isolated from the concurrent m1_physics task.  It
uses the read-only elevation_v1 manufacturing and fast Timoshenko interfaces
for geometry and re-analysis, while keeping its evidence ledger local.
"""

ENGINEERING_RELEASE = False

__all__ = ["ENGINEERING_RELEASE"]
