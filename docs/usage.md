# 사용법

## PP-OCRv5 모델 (선택)

읽는 모델이 같은 말을 끝없이 반복하면, 그 이미지만 PP-OCRv5(CPU)로 다시 읽습니다. 모델이 없어도 읽기는 됩니다. 이때 반복이 생긴 이미지는 "루프, 대체 불가"로 표시됩니다.

아래 명령은 이 저장소의 `.venv` 를 씁니다. 새 창을 설치 파일로만 깔았다면 저장소를 받아 `setup_venv.bat` 을 먼저 실행하세요. 받은 모델은 설치한 앱도 함께 씁니다.

한 번만 실행하면 `%USERPROFILE%\.paddlex\official_models` 에 받습니다. 이 명령은 인터넷을 씁니다.

```
.venv\Scripts\python -c "from paddleocr import PaddleOCR; PaddleOCR(text_recognition_model_name='PP-OCRv5_server_rec', use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)"
```

한국어 글도 읽는다면 한국어 인식 모델을 더 받습니다.

```
.venv\Scripts\python -c "from paddleocr import PaddleOCR; PaddleOCR(lang='korean', use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)"
```

다른 폴더에 두었으면 창의 "PP-OCRv5 모델 폴더"나 `--ppocr-dir` 로 지정합니다.

## 모델 고르기

새 창의 점검 화면에 있는 "읽기·번역 모델"에서 고릅니다. 왼쪽의 "읽기·번역 모델 고르기"를 눌러도 갑니다. 목록에는 이 PC 의 Ollama 에 설치된 모델만 나오고, 클라우드 모델과 임베딩 전용 모델은 빠집니다.

| 칸 | 기본값 |
|---|---|
| 가로 글 읽기 | `qwen2.5vl:7b` |
| 번역: 언어에 맞게 | `Hy-MT3-30B-A3B` |
| 번역: 빠르게 | `gemma4:latest` |
| 번역: 그 밖의 언어 | "언어에 맞게"와 같은 모델. 영어·일본어·중국어가 아닌 글에 쓰며, "빠르게"를 고르면 쓰지 않습니다. |

- 고른 값은 다음에 켤 때도 남습니다. "기본값으로 되돌리기"는 이 네 칸만 되돌립니다. 명령줄과 이전 창에는 적용되지 않습니다.
- 세로 글을 읽는 PaddleOCR-VL 과 반복 루프를 대체하는 PP-OCRv5 는 바꿀 수 없습니다.
- 비전 기능이 없는 모델을 읽기에 고르거나, PC 의 메모리에 비해 너무 큰 모델을 고르면 경고합니다. 막지는 않습니다.
- 기본값이 아닌 모델의 품질은 재지 않았습니다. 요청문과 생성 옵션은 기본 모델에 맞춘 그대로 씁니다.

## Linux

Windows 의 `.bat` 자리에 `.sh` 를 씁니다. Python 3.11(`python3.11`)이 필요하고, 이 문서의 `.venv\Scripts\python` 은 `.venv/bin/python` 으로, 경로의 `\` 는 `/` 로 바꿔 읽으세요. PP-OCRv5 모델 폴더는 `~/.paddlex/official_models` 입니다.

| 스크립트 | 하는 일 |
|---|---|
| `./setup_venv.sh` | `.venv` 를 만들고 패키지를 받습니다. 명령줄만 쓰면 이것으로 충분합니다. |
| `./run.sh` | 읽기만 되는 이전 창을 엽니다. |
| `./run_tauri.sh` | 새 창을 개발용으로 엽니다. 설치본의 네트워크 차단(seccomp)은 걸리지 않습니다. |
| `scripts/build_tauri.sh` | deb 와 AppImage 를 `app/src-tauri/target/release/bundle/` 에 만듭니다(Ubuntu·Debian). Ubuntu 24.04 에서만 확인했습니다. GTK 구성이 다른 배포판에서는 AppImage 단계에서 멈출 수 있습니다. |

새 창을 열거나 빌드하려면 Rust, Node.js 와 다음 패키지가 필요합니다.

```
sudo apt install libwebkit2gtk-4.1-dev librsvg2-dev build-essential file
```

- 시스템 라이브러리를 쓰는 Python 3.11 로 빌드하세요. OpenSSL 을 따로 품은 Python(uv 가 받는 것 등)이면 라이선스 고지 단계에서 멈춥니다.
- 결과 폴더가 NFS·SMB·sshfs 같은 네트워크 마운트면 시작하지 않습니다.
- "폴더 열기"는 D-Bus 로 파일 관리자(GNOME 파일, Dolphin 등)에 부탁합니다.

## 명령줄

```
.venv\Scripts\python -m local_ocr read 사진.png 폴더 --out 결과 [--direction auto|horizontal|vertical]
.venv\Scripts\python -m local_ocr read 폴더 --out 결과 --translate [--translate-fast]
.venv\Scripts\python -m local_ocr translate 결과\사진.txt --out 결과 [--lang fr]
.venv\Scripts\python -m local_ocr direction page.png
.venv\Scripts\python -m local_ocr check
```

`translate` 는 이미 읽은 글 파일만 번역하고, `direction` 은 글 방향만, `check` 는 Ollama 와 모델이 준비됐는지 봅니다. 가로 글 모델은 `--horizontal-model`, 번역 모델은 `--translate-model`, `--translate-model-fast` 로 바꿉니다. 영어·일본어·중국어 밖의 언어에 다른 모델을 쓰려면 `--translate-model-other` 를 줍니다. 전체 옵션은 `--help` 로 봅니다.

## 저장되는 파일

| 파일 | 내용 |
|---|---|
| `이름.txt` | 읽은 글 |
| `이름.ko.txt` | 한국어 번역 |
| `summary.csv` | 이미지마다 방향, 모델, 루프 대체 여부, 처리 시간, 오류, 번역 상태 |
| `translate_summary.csv` | 번역만 따로 했을 때의 요약 |

같은 이름이 있으면 `이름_1.txt` 처럼 새 이름으로 저장합니다.

## 번역

- 기본은 `Hy-MT3-30B-A3B` 로 모든 언어를 번역합니다. "빠르게"는 기본으로 `gemma4:latest` 를 쓰며, 빠르지만 뜻이 틀리는 곳이 더 많습니다.
- 언어는 문자와 흔한 낱말로 가립니다. 틀리면 창이나 `--lang` 으로 직접 고릅니다. 원문이 한국어면 건너뜁니다.
- 문단마다(긴 문단은 더 나눠) 번역해 제자리에 넣습니다. 빈 답, 잘린 답, 반복된 답은 한 번 더 묻습니다. 그래도 이상하면 그 답 앞에 `[확인 필요: …]` 를 붙이고, 답을 얻지 못한 부분은 `[번역 실패: …]` 와 원문을 남깁니다. 얻은 답이 하나도 없거나 도중에 모델 오류가 나면 `.ko.txt` 를 만들지 않고 요약 파일에 오류로 적습니다. 번역 도중에 중단한 파일도 저장하지 않습니다. 마지막 부분까지 번역한 뒤라면 저장될 수 있습니다.

## 실행 파일 만들기

- `scripts\build_tauri.bat`: 새 창의 설치 파일을 `app\src-tauri\target\release\bundle\nsis\` 에 만듭니다. 라이브러리의 라이선스 고지(`THIRD_PARTY_NOTICES.txt`)도 만들어 함께 넣습니다.
- `scripts\build_exe.bat`: 이전 창을 `dist\LocalOCR.exe` 하나로 묶습니다.

모델은 묶지 않습니다. 만든 파일을 다른 사람에게 나눠 줄 때는 [함께 묶이는 라이브러리의 라이선스](design.md#모델과-라이브러리의-라이선스)를 확인하세요.
