"""Start: python app.py [images or folders ...]  -> window.
python app.py read <images...> --out DIR [...]  -> same as `python -m local_ocr read` (also works with LocalOCR.exe)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    # windowed exe / pythonw: no console, and libraries that print (paddlex logging, tqdm) would fail on None
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    if len(sys.argv) > 1 and sys.argv[1] in ("read", "direction"):
        from local_ocr.__main__ import main as cli_main
        sys.exit(cli_main(sys.argv[1:]))
    from local_ocr.gui import main
    sys.exit(main())
