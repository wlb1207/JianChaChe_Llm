"""Serialize this project's native MAPDL jobs across desktop and experiment workers."""
from contextlib import contextmanager
from pathlib import Path
import msvcrt
import time
from threading import Event

# One desktop request per Python process. Standalone jobs leave this unset.
cancel_requested = Event()


class SearchCancelled(Exception):
    """Stop between steps, never interrupt an active solve or its archive receipt."""


def check_cancelled():
    if cancel_requested.is_set():
        raise SearchCancelled()


@contextmanager
def solver_execution_lock(root, *, read_only=False):
    root = Path(root)
    path = root / ".shared_mapdl_execution.lock"
    # A sealed RST readback takes the same exclusive byte lock as a solver
    # without requesting write access, creating a directory or seeding a file.
    if read_only:
        if not path.is_file() or path.stat().st_size == 0:
            raise FileNotFoundError("Missing established solver lock for read-only replay")
    else:
        root.mkdir(parents=True, exist_ok=True)
    with path.open("rb" if read_only else "a+b") as handle:
        if not read_only and handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        start = time.monotonic()
        while True:
            check_cancelled()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic()-start > 1800:
                    raise TimeoutError("Another project MAPDL evaluation still owns the solver lock")
                time.sleep(.5)
        try:
            check_cancelled()
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
