# 설계

## 읽는 순서

1. 이미지마다 글 방향을 가립니다. 언어 모델 없이 글자 덩어리의 모양으로 판단합니다(`local_ocr/direction.py`).
2. 가로 글은 `qwen2.5vl:7b`, 세로·섞임·모름은 `PaddleOCR-VL-1.5` 로 읽습니다. 섞임과 모름은 결과에 표시합니다.
3. 같은 모델을 쓸 이미지를 모아 읽고, 모델은 한 번에 하나만 올립니다. VRAM 8GB 에 맞추기 위해서입니다.
4. 출력이 반복 루프로 판정되면(`local_ocr/loop.py`) 그 이미지만 PP-OCRv5(CPU) 결과로 바꾸고 표시합니다.

## 모델을 고른 근거

2026년 12월에 PC 한 대(VRAM 8GB)에서 쟀습니다. 표본이 작아 순위를 가늠하는 정도로만 보세요.

읽기는 글자 오류율(CER, 낮을수록 좋음)로 비교했습니다. 만들어 낸 일본어·중국어·한국어 문단 이미지입니다.

| 모델 | 세로 36장 | 가로 18장 |
|---|---|---|
| PaddleOCR-VL-1.5 | **4.4%** | 4.4% |
| qwen2.5vl:7b | 68.5% | **1.5%** |
| PP-OCRv5 (CPU) | 28.0% | 20.1% |

앱이 읽을 때와 같은 프롬프트와 생성 옵션(temperature 0, seed 42, `num_ctx` 8192, `num_predict` 3072)으로 읽었습니다. 반복 한도 오류가 나면 한 번만 다시 읽었고, 그래도 출력이 없으면 빈 결과로 채점했습니다. 오류율은 이미지마다 200% 를 상한으로 두고 평균했습니다. PP-OCRv5 는 문서 방향·왜곡 보정을 끄고, 언어를 미리 알려 주고 쟀습니다.

세로 글에서 qwen2.5vl 의 오류율이 큰 것은 반복 루프의 영향이 큽니다. PP-OCRv5 는 이 측정에서 반복 루프가 없어 대체용으로 씁니다.

번역은 11개 언어 글 33개를 이미지에서 읽은 뒤 옮겼습니다. 다른 언어 모델이 모델 이름을 모르는 채 1~5점으로 매겼습니다.

| 모델 | 영·일·중 9개 | 그 밖의 8개 언어 24개 | 뜻이 틀린 글 |
|---|---|---|---|
| Hy-MT3-30B-A3B (기본) | 4.44 | 3.17 | 33개 중 15개 |
| gemma4:latest (빠르게) | 3.78 | 3.00 | 33개 중 21개 |

기본 모델의 언어별 평균은 힌디어가 1.67점, 러시아어와 태국어가 2.67점으로 가장 낮았습니다. 힌디어는 글 방향을 가리지 못해 글이 깨진 채 읽힌 영향이 큽니다.

## 모델 고르기

새 창에서는 가로 글 모델과 번역 모델을 바꿀 수 있습니다. 세로 글은 고정입니다. PaddleOCR-VL 에 맞춘 짧은 요청문(`OCR:`)을 쓰고, 위 측정에서 다른 모델과 차이가 컸기 때문입니다. PP-OCRv5 는 Ollama 모델이 아니라서 역시 고정입니다.

- 목록은 `check` 명령이 Ollama 의 `/api/tags` 에서 읽습니다. 비전 기능은 응답의 `capabilities` 로 판단하고, 거기에 없으면 `/api/show` 에 묻습니다. 그래도 모르면 "확인하지 못함"으로 둡니다.
- 크기 경고는 모델 파일 크기의 1.1배를 그 PC 의 메모리와 비교합니다. VRAM 과 RAM 70% 의 합보다 크면 경고하고, VRAM 보다 크기만 하면 느리다고 알립니다. 배율은 어림값입니다. VRAM 은 NVIDIA 드라이버, 없으면 Windows 레지스트리나 Linux 의 amdgpu 정보에서 읽습니다. 1GB 가 안 되거나 알 수 없으면 RAM 만으로 비교합니다.
- 고른 값은 창의 다른 설정과 함께 웹뷰의 로컬 저장소에 두고, 엔진에는 명령줄 옵션으로 넘깁니다. 엔진을 강제로 끝낸 뒤 모델을 내릴 때도 같은 옵션을 넘깁니다.

## 로컬 전용

- 모델 주소는 `127.0.0.1`, `::1`, `localhost` 만 받습니다.
- 파이썬 엔진은 루프백이 아닌 곳으로의 연결과 이름 조회를 막습니다(감사 훅, `local_ocr/netguard.py`). 파이썬을 거치지 않는 네이티브 코드의 소켓은 이 훅이 보지 못합니다.
- 새 창은 앱에 묶인 파일만 열고(CSP), WebView2 의 백그라운드 통신을 끕니다(`app/src-tauri/src/lib.rs`).
- Linux 설치본에서는 창과 WebKitGTK 프로세스가 IP 소켓을 아예 만들지 못합니다. 창을 띄우기 전에 seccomp 필터를 걸고, 막힌 프록시도 지정합니다(`app/src-tauri/src/offline.rs`). 필터를 걸 수 없으면 앱이 시작하지 않습니다. 엔진은 Ollama 에 연결해야 해서 필터 밖에서 돌고, 위의 감사 훅으로 막습니다. 유닉스 소켓은 열려 있으므로 D-Bus 나 systemd-resolved 같은 시스템 서비스를 거치는 통신까지 막지는 못합니다.
- 네트워크 공유에 있는 이미지를 고르면 명령줄과 이전 창은 그 파일을 읽어 옵니다. 저장은 이 PC 안에만 합니다.
- 클라우드 모델은 쓰지 않습니다. 결과 폴더가 네트워크 공유나 네트워크 드라이브(Linux 는 NFS·SMB·sshfs 같은 마운트)면 시작하지 않습니다.
- PaddleX 의 모델 서버 확인과 Hugging Face 접속·텔레메트리는 앱 프로세스 안에서 끕니다.

Ollama 자체의 통신은 앱이 막지 못합니다. 클라우드 기능을 끄려면 `~/.ollama/server.json` 에 `"disable_ollama_cloud": true` 를 넣거나 `OLLAMA_NO_CLOUD=1` 을 설정하고, 자동 업데이트는 Ollama 설정에서 끕니다.

## 코드

시작점은 네 곳입니다.

| 실행 | 시작점 |
|---|---|
| 명령줄 `python -m local_ocr` | `local_ocr/__main__.py` → `cli.py` |
| 새 창 `run_tauri.bat`, 설치한 앱 | `app/src-tauri/src/main.rs` → `lib.rs`, 화면은 `app/src/main.ts` |
| 설치본에 묶인 엔진 `local-ocr-engine.exe` | `scripts/engine_main.py` → `local_ocr/cli.py` |
| 이전 창 `run.bat`, `LocalOCR.exe` | `scripts/gui_main.py` → `local_ocr/gui.py` |

엔진 `local_ocr/`

| 파일 | 하는 일 |
|---|---|
| `cli.py`, `jsonl.py` | 명령줄, 창과 주고받는 JSON 줄 |
| `settings.py` | 설정값, 기본 모델, 설정에 따라 쓸 모델 |
| `files.py` | 입력 이미지 찾기, 겹치지 않는 저장 이름, CSV 쓰기, 네트워크 경로 거부 |
| `check.py` | 시작 전 점검, 점검 화면 내용, 남은 모델 내리기 |
| `read.py`, `direction.py`, `loop.py` | 읽기 흐름, 글 방향 판별, 반복 루프 판정 |
| `translate.py`, `translate_text.py`, `lang.py` | 번역 흐름, 글 나누기·요청문·답 검사, 언어 판별 |
| `ollama.py`, `ppocr.py` | 모델 호출: Ollama, PP-OCRv5(CPU) |
| `memory.py` | 이 PC 의 RAM 과 VRAM 크기 |
| `netguard.py` | 이 PC 밖으로의 연결 차단 |
| `gui.py` | 이전 창 |

새 창 `app/`

| 파일 | 하는 일 |
|---|---|
| `src/main.ts` | 단추·입력·엔진 이벤트 연결 |
| `src/view.ts`, `check-view.ts`, `model-view.ts`, `zoom-view.ts` | 목록·이미지·대역 글·상태줄, 준비 상태(시트와 준비 화면), 모델 고르기, 큰 그림 확대·끌기 |
| `src/state.ts`, `check.ts`, `models.ts`, `screen.ts`, `zoom.ts` | 화면 없이 시험하는 상태 계산, 점검 항목, 모델 목록과 경고, 번역 선택·시작 막기·화면 고르기, 확대 비율 계산 |
| `src/ui.ts`, `prefs.ts`, `dom.ts` | 지금 화면 상태, 저장된 설정, 작은 도우미 |
| `src-tauri/src/lib.rs` | 창 만들기, 점검 명령, 닫기 처리 |
| `src-tauri/src/job.rs`, `engine.rs` | 작업 시작·중단, 엔진 프로세스와 명령 인자 |
| `src-tauri/src/paths.rs` | 경로 확인, 미리보기, 탐색기 열기 |
| `src-tauri/src/offline.rs` | Linux 의 네트워크 차단, 차단 밖에서 엔진 띄우기 |

그 밖에 `scripts/` 는 빌드 스크립트, `tests/` 와 `testdata/` 는 엔진 시험(공용 가짜 모델은 `tests/helpers.py`)입니다.

새 창은 엔진을 자식 프로세스로 띄우고 JSON 을 한 줄씩 주고받습니다(`read --jsonl`, `translate --jsonl`). 표준입력에 `stop` 을 쓰거나 닫으면 중단합니다. 180초 안에 멈추지 않으면 창이 엔진을 끝내고 `unload` 로 모델을 내립니다.

## 모델과 라이브러리의 라이선스

모델은 이 저장소와 설치 파일에 들어 있지 않고, 사용자가 직접 받습니다. 2026-12-26 에 배포 페이지나 Ollama 의 표기로 확인한 라이선스입니다.

| 모델 | 라이선스 |
|---|---|
| PaddleOCR-VL-1.5, PP-OCRv5 | Apache-2.0 |
| Qwen2.5-VL-7B | Apache-2.0 |
| Hy-MT3-30B-A3B | Apache-2.0 |
| gemma4 | Apache-2.0 |

저장소에는 라이브러리 코드도 들어 있지 않습니다. 다만 빌드한 설치 파일과 실행 파일에는 라이브러리가 함께 묶이므로, 나눠 주려면 각 라이선스 고지를 함께 넣어야 합니다. MPL 코드와 LGPL 라이브러리는 고치지 않았더라도 소스를 제공하고 구할 방법을 알려야 합니다. LGPL 라이브러리는 받는 사람이 고친 판으로 바꿔 쓸 수 있어야 합니다. `scripts\build_exe.bat` 은 Qt 까지 파일 하나로 묶으므로, 나눠 주기 전에 이 조건을 맞출 방법부터 정해야 합니다.

새 창의 설치 파일에는 이 고지를 모은 `THIRD_PARTY_NOTICES.txt` 가 들어갑니다. `scripts\build_tauri.bat` 이 빌드할 때마다 `scripts/third_party_notices.py` 로 실제로 묶인 Python 패키지, Rust 크레이트(Python 패키지 안의 것 포함), npm 패키지를 찾아 라이선스 원문과 소스 주소를 적습니다. 라이선스 원문을 못 찾은 구성요소가 있으면 빌드가 멈춥니다. Paddle 에 든 DLL 처럼 패키지의 고지만으로 모자란 것은 스크립트의 고정 목록과 `scripts/licenses/` 의 원문으로 채우므로, 두 패키지의 버전을 바꾸면 이 목록도 다시 확인해야 합니다. `scripts\build_exe.bat` 결과에는 고지가 들어가지 않습니다.

Linux 의 `scripts/build_tauri.sh` 도 같은 스크립트로 고지를 만듭니다. 여기에 PyInstaller 와 AppImage 가 배포판에서 가져온 라이브러리(WebKitGTK, GTK 등)를 deb 패키지별로 더하고, 출처를 모르는 파일이 있으면 멈춥니다. AppImage 도구는 배포판 라이브러리의 rpath 와 WebKitGTK 안의 경로를 고칩니다.

특히 볼 것은 다음과 같습니다.

- Linux 설치본에서 뺀 GPL 라이브러리: GNU Readline 과 GDBM(Python 의 `readline`·`dbm` 모듈을 빼서 엔진에 들어가지 않음), JBIG-KIT(AppImage 에서 GTK 의 TIFF 읽기 모듈과 거기에만 쓰는 libtiff 까지 함께 뺌). 앱은 TIFF 를 GTK 로 읽지 않습니다. 읽을 때는 엔진의 Pillow 가, 미리보기에서는 Rust 의 `image` 크레이트가 풉니다. 배포판 패키지로 다시 들어오면 고지를 만드는 단계에서 빌드가 멈추고, CI 는 두 설치본의 파일 이름과 내용도 찾아봅니다.
- Linux 설치본에 남은 GPL 표기: 배포판 패키지의 고지에는 GPL 이 자주 나오지만, 함께 묶인 라이브러리에는 LGPL 이나 다른 허용 라이선스를 고를 수 있거나(Nettle, libidn2, libunistring, elfutils, FreeType 등) 예외가 붙거나(GCC 런타임), GPL 이 도구·시험·빌드 파일에만 걸린 것으로 보입니다(liblzma, util-linux, systemd 등). 패키지 고지를 기준으로 본 것이고 파일 하나하나를 확인하지는 않았습니다.
- Linux 에만 든 것: OpenCV 의 Qt 5(LGPL-3.0), Paddle 의 OpenVINO·oneTBB(Apache-2.0), AppImage 의 WebKitGTK·GTK 등(LGPL)과 실행 부분에 정적으로 묶인 libfuse(LGPL-2.1)
- LGPL: PySide6(`scripts\build_exe.bat` 결과에만), python-bidi, crc32c, OpenCV 에 든 FFmpeg, Shapely 에 든 GEOS
- MPL-2.0: certifi, tqdm(MPL-2.0 AND MIT), 일부 Rust 크레이트
- PaddlePaddle(Apache-2.0)에 함께 든 Intel MKL·OpenMP 등의 DLL(Intel Simplified Software License: 수정과 역공학 금지), GCC 런타임(GPL-3.0 과 런타임 예외), libquadmath(LGPL)
- PyInstaller 는 GPL 이지만, 만들어진 실행 파일에는 적용되지 않는 예외가 있습니다.
