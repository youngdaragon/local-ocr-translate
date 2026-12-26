"""`python -m local_ocr`: the command line (cli.py)."""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
