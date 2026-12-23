"""Non-blocking, OS-owned state locks on both Windows and POSIX."""
from __future__ import annotations

import errno
import os
from pathlib import Path
from typing import BinaryIO


def acquire_process_lock(path: Path) -> BinaryIO:
    """Keep the returned handle open; closing it releases the OS lock.

    Never delete the lock file: replacing it would allow two owners to lock
    different files at the same pathname. Windows can lock past EOF, so the
    empty file needs no initialization or write-before-lock race.
    """
    stream = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        stream.close()
        if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
            raise RuntimeError("Only one Workbench process may own this state directory") from exc
        raise
    except BaseException:
        stream.close()
        raise
    return stream
