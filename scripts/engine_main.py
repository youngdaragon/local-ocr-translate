"""Entry point of the bundled engine (scripts/build_tauri.bat -> local-ocr-engine.exe): the same CLI as
`python -m local_ocr` (read, read --jsonl, check, direction). The Tauri window runs it as a child process."""
import os
import sys

if not getattr(sys, "frozen", False):  # run from source: the package is one folder up
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from local_ocr.cli import main

if __name__ == "__main__":
    sys.exit(main())
