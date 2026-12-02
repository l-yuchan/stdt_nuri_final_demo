# 누리 가이드 (nuri-device)

서울상상나라 키오스크 데모입니다. **고정 질문 3개 → 한국어 녹음 또는 키보드 답변 → 상상이와 추천 활동**을 보여 줍니다. 전사문은 다음 질문으로 넘어가기 전에 수정할 수 있습니다. 모델은 마지막에 한 번만 추론하며, 데모는 녹음 원본과 답변을 보관하지 않습니다.

- **입력:** 키보드는 항상 사용할 수 있습니다. 마이크를 사용하려면 [음성 입력 준비](#음성-입력-준비)를 따릅니다.
- **실물 LED:** [Arduino 4대의 전시별 핀 배선표](../docs/arduino_wire_numbering.csv)가 있습니다. 앱은 Arduino 모드에서 A–D USB 포트를 설정하고, v2 펌웨어의 보드 ID와 운영자가 등록한 활동별 배선이 맞을 때만 점등을 요청합니다. 화면은 시리얼로 확인된 상태, 미연결, 미확인을 구분합니다.
- **영수증:** Chrome에서 PDF로 저장하고, QR 이미지 파일로 이전 결과를 다시 볼 수 있습니다. 실물 프린터·OS 인쇄 큐와 웹캠은 연동하지 않습니다. [상상이 탐험 티켓 예시](../docs/영수증_예시.png)는 레이아웃 참고입니다.
- **결과 데이터:** 누리 영역 1·2위 조합에 대응하는 상상이 20종은 팀 확정이며 앱에 반영되어 있습니다. 상상이별 추천 활동·순서와 1층 화면 지도는 아직 시연용입니다. [확정·임시 데이터 목록](data/README.md)을 참고하세요.

## 빠른 시작: Windows PowerShell 무장비 리허설

저장소의 `nuri-device` 디렉터리에서 실행합니다. 인터넷이 연결된 상태에서 처음 한 번 `uv`로 환경을 준비합니다. `.python-version`은 리허설용 CPython 3.13.13을 지정하고, `uv.lock`은 설치할 의존성을 고정합니다. 기본 설치에는 `voice` 추가 의존성이 포함되지 않아 `sounddevice`와 `faster-whisper`를 설치하지 않습니다. SciPy는 scikit-learn의 의존성으로 설치될 수 있습니다.

```powershell
uv sync --locked
$env:NURI_DEVICE_CONFIG = (Resolve-Path .\config.rehearsal.toml).Path
.\.venv\Scripts\python.exe -m nuri_device serve
```

브라우저에서 [http://127.0.0.1:8770](http://127.0.0.1:8770)을 엽니다. 환경을 준비한 뒤에는 `uv sync`를 다시 실행하지 않고 위의 설정 지정과 `.venv` 실행 명령만 사용합니다. 서버 시작 시 의존성을 다시 해석하거나 다운로드하지 않습니다.

`nuri-mvp`는 옆 디렉터리에서 편집 가능 설치하므로 두 디렉터리를 나란히 둡니다. 모델은 설치 패키지에 포함된 파일이 아니라 [`../nuri-mvp/models/area_model.joblib`](../nuri-mvp/models/area_model.joblib)입니다. 현재 모델의 [`metadata.json`](../nuri-mvp/models/metadata.json)은 학습 당시 CPython 3.14.4와 scikit-learn 1.9.1을 기록합니다. 리허설 Python은 3.13.13이지만 저장된 모델을 읽는 scikit-learn 버전은 학습 때와 같은 1.9.1로 고정합니다. `nuri-mvp`를 설치하는 것만으로는 모델 파일이나 학습 버전이 맞는지 확인되지 않습니다.

다른 체크아웃에서도 동일한 리허설 모델을 사용하는지 확인하려면 `nuri-device`에서 아래 명령을 실행합니다. `True`여야 합니다.

```powershell
(Get-FileHash ..\nuri-mvp\models\area_model.joblib -Algorithm SHA256).Hash -eq '272ff344617482b5ec38b738b66de8a077db5dc640cdab6ee75015640de82bb1'
```

### 오프라인 콜드 재시작 확인

1. 연결된 상태에서 위 명령으로 한 번 시작해 모델 로드와 면담 흐름을 미리 확인합니다. **면담 시작**을 누르고 첫 질문에 가상 답변 `아이가 종이에 동물을 그리고 색연필로 색칠했어요.`를 입력한 뒤, 나머지 두 질문은 **건너뛰기**로 진행합니다. 상상이 이름과 그림, 추천 활동 및 1F 임시 안내도가 나오는지 봅니다.
2. 서버를 `Ctrl+C`로 종료하고 인터넷 연결을 끊습니다. 같은 설정과 `.venv` 실행 명령으로 서버를 새로 시작하고, 브라우저에서 같은 로컬 주소를 `Ctrl+F5`로 새로고침합니다. 첫 화면에 **키보드로 입력**이 표시되고 질문 화면에는 녹음 조작이 없는지 확인한 뒤, 같은 가상 답변으로 다시 결과를 봅니다. 안내도는 소프트웨어 표시 모드여야 합니다. **새 면담**으로 돌아가면 소프트웨어 표시가 초기화되어야 합니다.

리허설 설정은 localhost에서 모의 LED만 사용하며 마이크·음성 전사(STT)·스피커 출력을 쓰지 않습니다. 소프트웨어 모드에서는 Arduino USB 운영자 패널이 표시되지 않습니다. 실제 Arduino 점등이나 음성 안내, 인쇄는 이 확인에 포함하지 않습니다. 실제 아동·보호자의 정보는 입력하지 않습니다.

### 영수증 PDF 저장과 QR 다시 보기

1. Chrome에서 면담을 마치고 결과 화면의 **영수증 PDF 저장**을 누릅니다. Chrome 인쇄 대화상자에서 대상(프린터)을 **PDF로 저장**으로 선택하고 **저장**을 누릅니다.
2. 저장한 PDF를 Chrome 또는 다른 PDF 뷰어에서 열고 QR이 선명하도록 확대합니다. Windows에서 `Win+Shift+S`로 QR 전체와 주변 흰 여백을 함께 캡처하고, 캡처 도구에서 PNG 파일로 저장합니다. JPEG와 WebP도 선택할 수 있습니다.
3. **새 면담**으로 돌아가 첫 화면에서 **QR 다시 보기**를 누르고 해당 이미지를 선택합니다. 처음 표시된 상상이와 추천 순서, 지도가 다시 표시됩니다. 재시작 후에도 같은 `runs` 디렉터리로 서버를 실행하고 첫 화면에서 같은 이미지를 선택하면 다시 볼 수 있습니다. 실물 지도에서는 저장 당시와 현재 확인된 배선이 일치하는 활동만 점등합니다.

QR 조회는 발급 후 24시간 동안 유효합니다. 기본 저장 위치는 `runs/demo-receipts.sqlite3`입니다. SQLite에는 조회 코드와 만료·형식 정보, 표시용 결과(상상이 ID·이름·영역·그림과 버전, 추천 활동 ID·제목·설명·순서와 시연 표시, 1층 지도), 재표시용 LED 상태와 해당 활동의 확인된 배선만 저장합니다. 아동·보호자 이름, 답변·전사·녹음 원본, 모델 점수는 저장하지 않습니다. QR에는 조회 코드만 들어 있습니다. 선택한 이미지는 브라우저 안에서만 읽고 앱에서 업로드하거나 보관하지 않습니다. PDF와 캡처 이미지는 사용자가 직접 저장한 파일입니다.

QR 생성에는 [PyPI의 `qrcode`](https://pypi.org/project/qrcode/)를 사용합니다. 브라우저 디코더는 [npm `jsqr` 1.4.0 배포본](https://registry.npmjs.org/jsqr/-/jsqr-1.4.0.tgz)의 `dist/jsQR.js`와 Apache-2.0 라이선스 원문을 `src/nuri_device/server/static/vendor/`에 그대로 포함합니다. 실행 중 CDN이나 npm에 접속하지 않습니다.

### 실물 장비 설정으로 전환

서버를 종료하고 리허설에 사용한 PowerShell에서 `Remove-Item Env:NURI_DEVICE_CONFIG`를 실행합니다. 기존 `config.toml`은 리허설에서 변경하지 않습니다. 파일이 없는 경우에만 `Copy-Item .\config.example.toml .\config.toml`로 만듭니다. 예시 설정은 마이크·STT를 켭니다. LED만 시험한다면 `[audio]`의 `mic_backend`와 `transcriber`를 둘 다 `"none"`으로 지정합니다. 음성과 LED는 필요한 장비만 아래와 같이 설정합니다. `.\.venv\Scripts\python.exe -m nuri_device serve`로 다시 시작하면 `config.toml`을 사용합니다.

## 음성 입력 준비

마이크와 STT를 켜거나 음성 루프 점검을 실행하기 전에, 인터넷이 연결된 상태에서 `nuri-device` 디렉터리에서 다음을 실행합니다.

```powershell
uv sync --locked --extra voice
```

`config.toml`의 `[audio]`에서 `mic_backend = "sounddevice"`와 사용할 `transcriber`를 지정합니다.

- `transcriber = "whisper_cli"`: `whisper-ko` 실행 파일(또는 래퍼)과 그 명령이 읽는 로컬 모델을 별도로 준비합니다. 이들은 `voice` 추가 설치에 포함되지 않습니다. `whisper_cli` 설정에는 실행할 명령을 지정합니다.
- `transcriber = "faster_whisper"`: 사용할 모델 가중치를 미리 내려받고 `whisper_model`에 로컬 모델 디렉터리 경로를 지정합니다. 모델 가중치는 `voice` 추가 설치에 포함되지 않습니다.

Windows는 자동 선택 시 WASAPI를 우선하고 장치의 기본 샘플레이트로 녹음합니다. 다른 마이크를 쓰려면 `[audio] input_device`에 이름 일부를 지정합니다.

## 실물 지도 연결

현재 앱의 추천·화면 지도는 1층 활동 16개만 사용합니다. 4대의 배선표를 확보한 것과 그 전시를 모두 앱에서 추천·점등할 수 있는 것은 별개입니다.

1. 보드에 A–D 라벨을 붙이고 운영자가 확인한 USB 포트에 `demo_a`–`demo_d` Uno 펌웨어를 각각 올립니다. 업로드는 기존 스케치를 덮어쓰므로 포트가 확실한 보드에만 실행합니다. 예: `pio run -d firmware/led_controller -e demo_a -t upload --upload-port COM23` (`COM23`은 예시).
2. `config.toml`의 `[led]`에 `backend = "arduino"`를 지정하고 서버를 시작합니다. 브라우저의 **운영자 설정 · Arduino USB 포트**에서 포트를 선택·저장한 뒤 보드 ID가 확인되는지 봅니다. 보드의 D2에 LED가 배선된 것을 확인한 경우, 해당 보드의 **D2 점검**으로 짧게 점등하고 실물 위치를 확인합니다. 저장한 포트는 `runs/arduino-ports.json`에 남습니다.
3. [4대 배선표의 읽는 법](data/README.md#실물-지도-배선)에 따라 전시 제목·핀을 실물과 대조하고, 확인한 항목만 `runs/demo-led-wiring.csv`에 `activity_id,board,pin` 열로 적습니다. `activity_id`는 [`data/exhibits.json`](data/exhibits.json)의 숫자 ID이지 원본 배선표의 전시 라벨이 아닙니다. 예를 들어 활동 `1`이 실제로 A의 D2에 연결되어 있을 때만 `1,A,D2`로 적습니다. `[led]`에 `demo_wiring = "runs/demo-led-wiring.csv"`를 지정하고 서버를 다시 시작합니다.

배선표를 지정하지 않거나 특정 활동의 행이 없으면 그 활동의 실물 LED를 켜지 않습니다. 보드 ID 응답이나 채널 상태 조회는 물리 LED가 켜졌다는 증거가 아닙니다. 시연 전에 추천 결과와 **새 면담** 초기화에 맞춰 지도에서 실제 점등과 소등을 확인합니다.

## 기존 단일 입력 프로토타입

`python -m nuri_device serve --prototype`은 기존 녹음 1회·텍스트 입력과 단일 보드 LED·음성 안내 화면을 실행합니다. CLI 입력은 `python -m nuri_device analyze --text "아이가 색종이를 오려 동물을 만들었어요."`로 실행합니다. 기존 프로토타입에서는 `.[semantic]`을 설치해 E5 지표 추출기를 쓰거나 `[ml] extractor = "tfidf"`로 설정해 Torch 없이 실행할 수 있습니다. 기본 데모는 별도 지표 추출기 없이 `nuri-mvp` 영역 모델만 사용합니다.

기존 프로토타입에서 음성 입력을 쓰는 경우에도 위의 [음성 입력 준비](#음성-입력-준비)가 필요합니다. 스피커를 지정하려면 `[speaker] output_device`에 이름 일부를 적습니다. 장치 인덱스는 열거할 때마다 바뀔 수 있습니다. 프로토타입 화면 오른쪽 위 **소리 켜짐/꺼짐** 버튼은 TTS만 제어합니다.

### 기존 프로토타입을 하드웨어 없이 돌리기

`config.toml`에서 `[led] backend = "mock"`, `[audio] mic_backend = "none"`,
`[speaker] backend = "null"`로 두면 화면·파이프라인만으로 전체 흐름을 확인할 수 있다.
LED mock은 보낸 명령을 `runs/led-mock.jsonl`에 그대로 남긴다.

## 점검 스크립트

```powershell
.\.venv\Scripts\python.exe -m nuri_device doctor
```

`doctor`는 선택된 백엔드·지표 수·설정된 모델 경로를 표시합니다. 실제 전사나 영역 모델의 로드·추론은 검증하지 않습니다. 영역 모델은 위 리허설에서 면담 결과까지 받아 확인합니다.

음성 장비를 따로 확인하려면 [음성 입력 준비](#음성-입력-준비)에 따라 `voice`를 설치하고 STT 모델을 준비한 뒤 아래를 실행합니다.

```powershell
.\.venv\Scripts\python.exe .\scripts\voice_loop_check.py
```

`voice_loop_check.py`는 한국어 문장을 스피커로 내보내고 같은 방에서 마이크로 받아 전사한 뒤,
키오스크와 같은 파이프라인에 넣는다. 결과 WAV와 `summary.json`은 `runs/voice-checks/`에 남는다.
`summary.json`의 `sequence_ratio`가 순서를 반영한 전사 일치도이고, `character_overlap`은 참고용이다.

## 구성

| 경로 | 내용 |
|---|---|
| `src/nuri_device/` | `pipeline.py`(흐름), `ml/`(추출·점수·추천), `hardware/`(LED·마이크·스피커), `server/`(웹 UI) |
| [`data/`](data/README.md) | 데모 질문·확정 상상이·임시 활동 추천과 1층 지도, 기존 프로토타입용 지표·배선 |
| `firmware/led_controller/` | 아두이노 우노 LED 펌웨어 (PlatformIO) |
| `docs/` | 아키텍처, 시리얼 프로토콜, 라즈베리 배포 |
| `runs/` | 장치별 Arduino 포트 설정, 데모 영수증 SQLite, 기존 프로토타입의 로그·녹음 등 로컬 실행 자료 |

## 문서

- [docs/architecture.md](docs/architecture.md) — 하드웨어 경계와 교체 지점
- [docs/led-protocol.md](docs/led-protocol.md) — 시리얼 명령 규약
- [docs/pi-deployment.md](docs/pi-deployment.md) — Raspberry Pi 5 이식 참고. 현재 필수 배포 경로가 아님
- [팀 프로젝트 방향](../docs/project-direction.md) · [실물 장비 포함 목표와 완료 기준](../docs/demo-implementation-plan.md)

## 팀에 공유할 때

- 공통 프로젝트 트리에서 `nuri-device/`와 `nuri-mvp/`를 나란히 두고, 모델 파일(`nuri-mvp/models/`)도 포함합니다. 전체 LED 원본 배선표와 팀의 캐릭터 확정 문서는 상위 `docs/`에 있으므로, 팀원이 자료 링크까지 보려면 상위 디렉터리 구조를 유지합니다.
- `.venv/`, `config.toml`, `runs/` 등 로컬 환경·실행 자료는 공유하지 않습니다. 팀원은 `uv sync --locked`와 `config.rehearsal.toml`로 시작하고, 실물을 연결할 때 USB 포트를 각자 설정합니다. 이미 검수한 라우팅 CSV가 있다면 `runs/` 전체가 아니라 해당 CSV만 따로 전달하고, 같은 보드 라벨과 배선인지 확인합니다.
- KICCE 관찰척도·사례집 발췌 지표와 `nuri-mvp` 모델 아티팩트는 팀·과목 범위 밖으로 공개하지 않습니다. 점검에는 가상 답변을 사용합니다.
