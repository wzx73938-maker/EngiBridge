"""Package entry point: `python -m engibridge`."""

from __future__ import annotations

import multiprocessing
import sys


def _run() -> int:
    multiprocessing.freeze_support()
    from engibridge.app import main

    return main()


if __name__ == "__main__":
    sys.exit(_run())
