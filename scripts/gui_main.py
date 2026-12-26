"""Entry point of the old window (run.bat, and scripts/build_exe.bat -> LocalOCR.exe).

python scripts/gui_main.py [images or folders ...]  -> window.
python scripts/gui_main.py read <images...> --out DIR [...]  -> same as `python -m local_ocr read` (also works with LocalOCR.exe)."""
import os
import sys

if not getattr(sys, "frozen", False):  # run from source: the package is one folder up
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if __name__ == "__main__":
    # windowed exe / pythonw: no console, and libraries that print (paddlex logging, tqdm) would fail on None
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    if len(sys.argv) > 1 and sys.argv[1] in ("read", "direction"):
        from local_ocr.cli import main as cli_main
        sys.exit(cli_main(sys.argv[1:]))
    from local_ocr.gui import main
    sys.exit(main())
