# 누리 가이드 (nuri-device)

서울상상나라 면담 키오스크입니다. 보호자는 고정 질문 세 개에 한국어로 답합니다. 답변을 마치면 키오스크에 상상이 이름과 그림이 나옵니다. 추천 활동과 층은 **상상이 탐험 티켓**에만 나오며, 티켓 QR을 읽으면 같은 결과를 다시 볼 수 있습니다.

## 시작

`nuri-device` 디렉터리에서 [uv](https://docs.astral.sh/uv/)로 실행합니다. 옆 디렉터리나 별도의 영역 모델은 필요 없습니다. `uv.lock`이 파이썬 의존성을, `.python-version`이 개발·리허설용 CPython 3.13.13을 지정합니다. 첫 실행에는 의존성을 받기 위한 인터넷 연결이 필요합니다.

```sh
uv run --locked nuri-device serve
```

Chrome에서 [키오스크](http://127.0.0.1:8770/)를 엽니다. 장치 설치와 점검은 별도의 [운영자 화면](http://127.0.0.1:8770/admin)에서 합니다. 키오스크에는 운영자 화면으로 가는 링크가 없습니다.

### 장비 없는 리허설

```sh
uv run --locked nuri-device serve --config config.rehearsal.toml
```

이 프로필은 모의 LED를 사용하며 마이크·전사·스피커·실물 인쇄를 쓰지 않습니다. 리허설은 `runs/rehearsal/`에 설정과 티켓을 저장하므로 일반 운영의 `runs/`과 섞이지 않습니다. 이 명령은 `config.toml`을 변경하지 않습니다.

1. 키오스크에서 `Enter`로 시작합니다. 한 질문에 가상 답변 `아이가 종이에 동물을 그리고 색연필로 색칠했어요.`를 입력하고 `Enter`로 확정합니다. 나머지 질문은 빈 상태에서 `Enter`로 건너뜁니다.
2. 상상이 이름과 그림이 나오는지 확인합니다. `Shift+F8`로 티켓 인쇄 대화상자를 열고 Chrome에서 **PDF로 저장**을 선택합니다. 티켓에 추천 활동·층·QR이 있는지 확인합니다.
3. 인터넷 없이 다시 시작하려면 첫 실행을 완료한 뒤 서버를 종료하고, 같은 명령에 `--offline`을 추가해 실행합니다. 브라우저를 새로고침하고 가상 답변으로 결과까지 확인합니다. 이 확인에 실제 아동·보호자 자료를 사용하지 않습니다.

### 키보드 조작

| 키 | 동작 |
|---|---|
| `Enter` | 시작 / 답변 확정 (빈 답변은 건너뜀, 전부 비울 수 없음) |
| `Shift+Enter` | 답변에 줄바꿈 |
| `Alt+↑` | 이전 질문 |
| `F2` | 녹음 시작 / 종료 (마이크와 전사 사용 시) |
| `Esc` | 녹음 취소 / 시작 화면으로 돌아가기 |
| `F4` / `Shift+F4` | 웹캠 / 이미지 파일로 티켓 QR 읽기 |
| `F8` / `Shift+F8` | Windows 프린터로 티켓 보내기 / 인쇄 대화상자에서 PDF로 저장 |

## 운영자 설정과 실물 장비

`config.toml`이 없다면 `config.example.toml`을 복사해 사용할 수 있습니다. 예시를 그대로 복사하면 Arduino와 마이크·전사를 사용하도록 설정됩니다. [운영자 화면]에서 LED 백엔드·배선 CSV, 마이크·전사, Windows 프린터 큐를 저장하면 해당 프로필의 `runs_dir/device-settings.json`에 기록되고 **서버 재시작 후** 적용됩니다. 웹캠 선택은 브라우저에 저장되며 USB 포트 배정과 함께 재시작 없이 적용됩니다. 웹캠 권한은 `127.0.0.1`, `localhost` 또는 HTTPS에서 허용할 수 있습니다.

[운영자 화면]: http://127.0.0.1:8770/admin

### 음성 입력 준비

```sh
uv run --locked --extra voice nuri-device serve
```

운영자 화면 또는 `config.toml`에서 마이크 백엔드를 `sounddevice`로 설정하고 전사기를 선택합니다.

- `faster_whisper`: 전사 가중치를 미리 준비하고 모델 항목에 로컬 디렉터리 경로를 지정합니다. 가중치는 `voice`에 포함되지 않습니다.
- `whisper_cli`: 로컬 모델을 사용하는 `whisper-ko` 실행 파일(또는 래퍼)을 별도로 준비합니다. 실행 파일 경로는 TOML의 `[audio] whisper_cli`에서 지정합니다.

Windows의 자동 장치 선택은 WASAPI를 우선합니다. 장치를 직접 고르려면 장치 이름 일부를 입력합니다. 질문 화면에 전사된 답변이 들어오면 확정하기 전에 수정할 수 있습니다.

### 실물 지도 연결

1. 보드에 A–D 라벨을 붙이고 확인한 USB 포트의 보드에 `demo_a`–`demo_d` Uno 펌웨어를 각각 올립니다. 업로드는 기존 스케치를 덮어씁니다. 예: `uv run --locked --with platformio pio run -d firmware/led_controller -e demo_a -t upload --upload-port COM23` (`COM23`은 예시).
2. LED 백엔드를 `arduino`로 설정하고 서버를 재시작합니다. 운영자 화면에서 포트를 선택·저장하고 보드 ID를 확인합니다. D2에 실제 LED가 배선된 보드만 **D2 점검**으로 짧게 점등해 위치를 확인합니다.
3. [원본 배선표](docs/arduino_wire_numbering.csv)는 전시 라벨과 핀 대조를 위한 자료일 뿐 앱에 넣을 수 있는 배선 파일이 아닙니다. [실물 지도 배선 안내](data/README.md#실물-지도-배선)에 따라 확인한 활동·슬롯·핀만 `activity_id,board,pin` 형식으로 기록합니다. 운영자 화면에서 이 CSV 경로를 저장하고 서버를 재시작합니다.

확인된 배선이 없는 활동에는 명령을 보내지 않습니다. 보드 ID 응답이나 채널 상태가 LED 점등을 보증하지는 않으므로 실물에서 점등과 초기화 소등을 확인하세요.

### 티켓 인쇄와 QR 조회

- **실물 인쇄:** Windows에서 제조사 드라이버로 테스트 페이지를 확인하고, 프린터의 **인쇄 기본 설정**에서 실제 롤 폭과 티켓 길이 및 급지·절단을 설정합니다. 예를 들어 Sewoo SLK-TS100에 80mm 롤을 쓴다면 티켓 한 장이 들어가는 사용자 지정 길이로 확인합니다. 운영자 화면에서 프린터 큐를 선택·저장하고 재시작합니다. 키오스크 결과에서 `F8`을 누르면 인쇄 대화상자 없이 설정한 큐에 보냅니다. 큐 접수는 종이 출력 성공을 뜻하지 않습니다. 출력이 없으면 Windows 큐와 전원·용지를 확인한 뒤에만 다시 보냅니다.
- **PDF 저장:** `Shift+F8`을 누르고 Chrome 인쇄 대화상자의 대상에서 **PDF로 저장**을 선택합니다. Windows 프린터 큐가 없어도 됩니다.
- **QR 조회:** 시작 화면에서 `F4`로 웹캠을 열고 종이나 다른 화면의 QR 전체를 카메라에 비춥니다. `Shift+F4`로는 QR과 흰 여백이 보이는 이미지 파일을 읽을 수 있습니다. 영상과 이미지는 서버로 전송하지 않으며, 판독된 조회 코드만 보냅니다.

티켓 QR은 발급 후 24시간 동안 유효합니다. 같은 실행 디렉터리를 사용하는 재시작에서도 조회할 수 있습니다. 데모의 티켓 SQLite는 기본 `runs/demo-receipts.sqlite3`에 있습니다. 티켓 조회용 결과와 배선 상태는 저장하지만, 데모는 아동·보호자 이름, 답변·전사·녹음 원본, 모델 점수를 보관하지 않습니다. 브라우저 QR 판독에 필요한 jsQR 배포본과 라이선스가 `src/nuri_device/server/static/vendor/`에 포함되어 있어 실행 중 CDN이 필요 없습니다.

이전 3개 활동 형식으로 발급한 티켓은 새 버전에서 조회할 수 없습니다.

## 기존 단일 입력 프로토타입

```sh
uv run --locked --extra semantic nuri-device serve --prototype
uv run --locked --extra semantic nuri-device analyze --text "아이가 색종이를 오려 동물을 만들었어요."
uv run --locked nuri-device doctor
```

이 화면은 기존 단일 입력, 1층 지도, LED와 결과 음성 안내를 사용합니다. `[ml] extractor = "tfidf"`로 설정하면 `--extra semantic` 없이 실행할 수 있습니다. 음성 입력에는 `--extra voice`가 필요합니다. Windows 음성 안내는 Microsoft Heami SAPI 음성을 사용하며, 재생 장치 지정은 `[speaker] output_device`에서 합니다. `doctor`는 선택된 백엔드와 지표 은행을 확인하지만 모델 추론이나 실제 전사를 실행하지 않습니다.

스피커 → 마이크 → 전사를 점검하려면 STT를 준비한 뒤 `uv run --locked --extra voice --extra semantic python scripts/voice_loop_check.py`를 실행합니다. WAV와 요약은 기본 `runs/voice-checks/`에 남습니다. 이 프로토타입은 입력·분석 로그를 기본 `runs/sessions.jsonl`에 남기므로 테스트에는 가상 답변을 사용합니다.

## 데이터와 배포

- [데모와 프로토타입 데이터](data/README.md) · [아키텍처](docs/architecture.md) · [LED 프로토콜](docs/led-protocol.md) · [Pi 배포 참고](docs/pi-deployment.md)
- 내장 영역 모델은 [`src/nuri_mvp/models/`](src/nuri_mvp/models/)에 있습니다. 학습 때와 같은 scikit-learn 1.9.1로 읽습니다. `area_model.joblib`의 SHA-256은 `272ff344617482b5ec38b738b66de8a077db5dc640cdab6ee75015640de82bb1`입니다.
- 팀원에게는 프로젝트 디렉터리 전체를 전달하되 `.venv/`, `config.toml`, `runs/` 등 로컬 자료는 제외합니다. 검증된 라우팅 CSV만 필요하면 같은 실물 배선인지 확인한 뒤 따로 전달합니다. 내장 모델과 KICCE 발췌 지표는 과목·팀 범위 밖으로 공개하지 않습니다.
