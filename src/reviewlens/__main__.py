"""Module entrypoint for python -m reviewlens."""

import sys

from reviewlens.cli import main

if __name__ == "__main__":
    sys.exit(main())
