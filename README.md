# local-ocr-translate

**외국어 이미지를 넣으면 글을 읽고(OCR) 한국어로 번역해 주는 Windows·Linux 데스크톱 앱입니다.** 읽기와 번역 모두 내 PC 안의 모델로 하며, 앱은 이미지와 글을 이 PC 에서 도는 Ollama 에만 넘깁니다.

- **읽기부터 번역까지 한 번에**: 번역을 "정확하게"나 "빠르게"로 고르면 이미지에서 읽은 글을 이어서 한국어로 옮깁니다. 이미 읽은 글만 따로 번역할 수도 있습니다.
- **번역하는 언어**: 영어, 일본어, 중국어, 프랑스어, 포르투갈어, 이탈리아어, 그리스어, 러시아어, 아랍어, 태국어, 힌디어로 시험했습니다. 스페인어와 독일어도 가려내지만 번역 품질은 재지 않았습니다. 방향은 외국어 → 한국어 하나이고, [언어마다 품질 차이](#한계)가 있습니다.
- **원문과 번역을 함께**: 화면에서 이미지 옆에 원문을 두고, 그 아래에 번역을 붙여 봅니다. 파일은 원문 `<이름>.txt` 와 번역 `<이름>.ko.txt` 로 따로 저장하고, 기존 파일은 덮어쓰지 않습니다.
- **세로쓰기도 읽기**: 세로쓰기와 가로쓰기를 자동으로 가려 맞는 모델로 읽습니다. 이미지 여러 장이나 폴더를 한 번에 넣을 수 있습니다.

## 로컬 전용

모델은 모두 이 PC 에서 돌리고, Ollama 도 이 PC 의 주소(`127.0.0.1`, `::1`, `localhost`)로만 연결합니다. 클라우드 모델과 네트워크 폴더 저장을 거부합니다. 실행 중에 모델을 내려받지도 않습니다. Ollama 는 별도 프로그램이라 자동 업데이트 같은 자체 통신이 있습니다. [막는 범위와 Ollama 설정](docs/design.md#로컬-전용)

## 필요한 것

- Windows 10/11 (Windows 11 에서 확인) 또는 Linux(x86_64, [아래](#linux)), [Python 3.11](https://www.python.org), [Ollama](https://ollama.com)
- NVIDIA GPU, VRAM 8GB 기준으로 만들었습니다. 기본 번역 모델은 VRAM 과 RAM 을 합쳐 약 20GB 를 씁니다.
- 번역까지 되는 창(Tauri)은 직접 빌드합니다. WebView2 런타임(Windows 11 기본 포함), Rust 1.93 이상, Node.js 22.22.2 이상(22.x) 또는 24.15 이상(24.x) 또는 26 이상, MSVC 빌드 도구

## 설치

1. 이 저장소를 받습니다.
2. Ollama 를 켜고 모델을 받습니다. 번역 모델은 둘 중 쓸 것만 받아도 됩니다.

   ```
   ollama pull hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF
   ollama pull qwen2.5vl:7b
   ollama pull hf.co/tencent/Hy-MT3-30B-A3B-GGUF:Q4_K_M
   ollama pull gemma4:latest
   ```

   차례로 세로 글 읽기, 가로 글 읽기, 번역 기본(19GB), 번역 "빠르게"용입니다.
3. `scripts\build_tauri.bat` 을 실행해 설치 파일을 만들고 설치합니다. 설치하지 않고 바로 열려면 `run_tauri.bat` 을 씁니다. 처음에는 필요한 패키지를 받습니다. 직접 빌드하지 않으려면 [Releases](https://github.com/youngdaragon/local-ocr-translate/releases)에서 `LocalOCR_*_x64-setup.exe` 를 받습니다. 아직 공개된 것이 없으면 [GitHub 에서 빌드한 설치 파일](#github-에서-빌드한-설치-파일)을 받습니다.
4. (선택) 모델이 같은 말을 반복할 때 대신 읽을 [PP-OCRv5 모델](docs/usage.md#pp-ocrv5-모델-선택)을 받습니다.

### Linux

Ubuntu 24.04 이상, Debian 13 이상처럼 glibc 2.39 이상인 x86_64 배포판용입니다. GitHub 의 Ubuntu 24.04 실행기에서 창과 엔진이 뜨는 것까지 확인했고, 실제 Linux PC 와 GPU 에서는 아직 확인하지 않았습니다.

1. [Releases](https://github.com/youngdaragon/local-ocr-translate/releases)에서 deb 나 AppImage 를 받습니다. 아직 공개된 것이 없으면 GitHub 에 로그인하고 [Linux packages 실행 목록](https://github.com/youngdaragon/local-ocr-translate/actions/workflows/build-linux.yml)에서 성공한 실행을 열어 `LocalOCR-linux-deb` 나 `LocalOCR-linux-appimage` 를 받고 압축을 풉니다.
2. deb 는 설치한 뒤 앱 목록에서 LocalOCR 을 열고, AppImage 는 바로 실행합니다. AppImage 에는 그래픽 드라이버 쪽 라이브러리(`libEGL.so.1`, `libGL.so.1`, `libGLESv2.so.2`)가 들어 있지 않습니다. 창이 뜨지 않거나 비어 있으면 배포판 패키지(Ubuntu·Debian 은 `libegl1`, `libgl1`, `libgles2`)를 설치하세요.

   ```
   sudo apt install ./LocalOCR_*_amd64.deb
   chmod +x LocalOCR_*.AppImage && ./LocalOCR_*.AppImage
   ```
3. Ollama 와 모델은 위 2번과 같이 따로 받습니다.

직접 빌드하거나 명령줄로 쓰는 방법은 [사용법의 Linux](docs/usage.md#linux)에 있습니다.

## 사용

1. 이미지나 폴더를 창에 끌어 놓습니다. 결과는 처음 이미지를 넣을 때 그 옆에 정한 `OCR 결과` 폴더에 저장하며, 이 폴더는 다음에도 그대로 씁니다. 설정의 저장·고급에서 바꿀 수 있습니다.
2. 위 도구줄의 **번역**에서 "안 함", "정확하게", "빠르게" 중 하나를 고릅니다. "안 함"이면 읽기만 하고, 나중에 "남은 장 번역"이나 "이 장 번역"으로 번역할 수 있습니다.
3. **읽기 시작**을 누릅니다. 왼쪽 목록에서 장을 누르면 가운데에 이미지, 오른쪽에 원문과 번역이 보입니다. 이미지는 처음에 칸에 맞춰 보이고, Ctrl+휠이나 그림 위의 −, +, 맞춤, 100% 단추(키보드 +, −, 0)로 확대·축소합니다. 칸보다 크면 휠로 스크롤하거나 끌어서 옮깁니다.

필요한 모델이 없으면 읽기 시작이 막히고, 창이 무엇이 없는지 설치 명령과 함께 알려 줍니다. 가로 글 읽기와 번역에 쓰는 모델은 오른쪽 위 설정의 **모델**에서, Ollama 에 이미 설치된 것 중에 [골라 바꿀 수 있습니다](docs/usage.md#모델-고르기).

Rust 와 Node.js 없이 쓰려면 `setup_venv.bat` 을 한 번 실행한 뒤 명령줄로 읽고 번역합니다.

```
.venv\Scripts\python -m local_ocr read 사진.png 폴더 --out 결과 --translate
```

읽기만 되는 이전 창은 `run.bat` 으로 엽니다. [명령줄 옵션, 저장 파일, 번역 설정](docs/usage.md)

## 한계

- 결과를 그대로 믿지 말고 원본과 대조하세요. 특히 숫자와 고유명사, 번역의 뜻이 틀릴 수 있습니다.
- 가로·세로가 섞인 신문 면, 옛 문헌, 만화는 글자를 빠뜨리거나 순서를 바꿔 읽기도 합니다. 돌아간 이미지는 바로 세워서 넣으세요.
- 힌디어·태국어·러시아어는 결과가 특히 나빴습니다. 힌디어는 글 방향을 가리지 못해 읽는 단계부터 글이 깨졌습니다. [측정값](docs/design.md#모델을-고른-근거)
- 기본 번역 모델은 30B 급이라 VRAM 8GB 를 넘어 CPU 도 함께 쓰므로 느립니다. 올리는 데 약 20초, 짧은 글 하나에 약 3초 걸렸습니다.

## 개발

| 위치 | 내용 |
|---|---|
| `local_ocr/` | 읽기·번역 엔진과 명령줄(Python). 시작점은 `python -m local_ocr` |
| `app/` | 창(Tauri): 화면은 `src/`, 엔진 실행은 `src-tauri/`. 개발 실행은 `run_tauri.bat` |
| `scripts/` | 설치 파일과 실행 파일 빌드 |
| `tests/`, `testdata/` | 엔진 시험과 시험 자료 |

```
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
cd app && npm ci && npm test && npm run build
cd src-tauri && cargo test
```

시험에는 모델이 필요 없습니다. 파일별 역할은 [코드 구조](docs/design.md#코드)에 있습니다.

### GitHub 에서 빌드한 설치 파일

main 에 push 하거나 PR 을 열면 GitHub Actions 가 `scripts\build_tauri.bat` 으로 설치 파일을 만들고 시험을 돌립니다. 저장소 관리자는 **Actions → Windows installer → Run workflow** 로 직접 돌릴 수도 있습니다.

1. GitHub 에 로그인하고 [Windows installer 실행 목록](https://github.com/youngdaragon/local-ocr-translate/actions/workflows/build-windows.yml)에서 성공한 실행을 엽니다. main 브랜치의 실행을 권합니다.
2. 아래쪽 **Artifacts** 에서 `LocalOCR-windows-setup` 을 받아 압축을 풀고 `LocalOCR_*_x64-setup.exe` 를 실행합니다. 받을 수 있는 기간은 기본 90일입니다.

코드 서명을 하지 않아 Windows 가 경고를 띄울 수 있습니다. WebView2 런타임(Windows 11 기본 포함)이 없으면 먼저 설치하세요. 모델은 들어 있지 않으니 위 [설치](#설치)의 2번대로 따로 받습니다. 함께 묶인 라이브러리의 라이선스 고지는 설치 폴더의 `THIRD_PARTY_NOTICES.txt` 에 있습니다.

새 버전을 내는 순서는 [릴리즈 절차](docs/releasing.md)에 있습니다.

## 라이선스

이 저장소의 코드는 [MIT 라이선스](LICENSE)를 따릅니다. 시험용 글꼴은 [SIL OFL 1.1](testdata/fonts/OFL.txt)입니다. 모델은 저장소에 들어 있지 않으며, 모델과 라이브러리는 [각자의 라이선스](docs/design.md#모델과-라이브러리의-라이선스)를 따릅니다.
