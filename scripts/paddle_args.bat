rem PyInstaller options for PaddleOCR, shared by build_tauri.bat and build_exe.bat: sets PADDLE_ARGS in the caller.
rem paddlex checks its dependencies through package metadata, so the metadata is copied too.
set "PADDLE_ARGS=--collect-all paddle --collect-all paddlex --collect-all paddleocr"
set "PADDLE_ARGS=%PADDLE_ARGS% --copy-metadata paddlex --copy-metadata paddleocr --copy-metadata paddlepaddle --copy-metadata opencv-contrib-python"
set "PADDLE_ARGS=%PADDLE_ARGS% --copy-metadata pyclipper --copy-metadata shapely --copy-metadata imagesize --copy-metadata pypdfium2"
set "PADDLE_ARGS=%PADDLE_ARGS% --copy-metadata python-bidi --copy-metadata numpy --copy-metadata pillow --copy-metadata pyyaml"
set "PADDLE_ARGS=%PADDLE_ARGS% --copy-metadata pydantic --copy-metadata requests --copy-metadata ujson --copy-metadata prettytable"
set "PADDLE_ARGS=%PADDLE_ARGS% --copy-metadata py-cpuinfo --copy-metadata ruamel.yaml --copy-metadata pandas --copy-metadata filelock"
set "PADDLE_ARGS=%PADDLE_ARGS% --copy-metadata colorlog --copy-metadata modelscope --copy-metadata huggingface_hub --copy-metadata aistudio_sdk"
set "PADDLE_ARGS=%PADDLE_ARGS% --copy-metadata chardet --copy-metadata packaging --copy-metadata typing_extensions --copy-metadata psutil"
