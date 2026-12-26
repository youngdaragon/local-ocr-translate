"""Entry point of the bundled engine (scripts/build_tauri.bat -> local-ocr-engine.exe): the same CLI as
`python -m local_ocr` (read, read --jsonl, check, direction). The Tauri window runs it as a child process."""
import sys

from local_ocr.cli import main

if __name__ == "__main__":
    sys.exit(main())
