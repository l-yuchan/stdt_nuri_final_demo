# 라즈베리 파이 5로 옮기기

> **선택 배포 참고.** 아래 절차는 기존 단일 입력 프로토타입(`serve --prototype`)용이며 Pi 실기에서는 검증되지 않았다. 현재 면담 데모는 랩탑을 기준으로 하며, 4대 Arduino는 [실물 지도 연결](../README.md#실물-지도-연결) 절차를 따른다.

## 0. 준비물

- Raspberry Pi 5 (8GB 권장), 64비트 Raspberry Pi OS (Bookworm)
- 1F 지도용 LED 16개 + 330Ω 저항 16개 (전시당 1개; Pi의 3.3V 핀에서 직접 16개를 켜면 전류가 부족하므로
  외부 5V + 트랜지스터/모스펫 드라이버 권장, GND 공통)
- USB 마이크, 3.5mm/USB 스피커(또는 HDMI 오디오), 모니터

## 1. 코드와 모델

두 저장소를 **같은 부모 디렉터리**에 둔다. `pyproject.toml`이 `../nuri-mvp`를 경로 의존성으로 보기 때문이다.

```sh
# 랩탑에서 (nuri-device와 nuri-mvp를 ~/nuri 아래에 나란히 둔다)
ssh pi@raspberrypi "mkdir -p ~/nuri"            # rsync는 중간 디렉터리를 만들지 않는다
rsync -a --exclude .venv --exclude .pio --exclude runs \
  nuri-device/ pi@raspberrypi:~/nuri/nuri-device/
rsync -a --exclude .venv --exclude .pytest_cache --exclude .ruff_cache \
  nuri-mvp/ pi@raspberrypi:~/nuri/nuri-mvp/
```

`nuri-mvp`는 모델 파일만이 아니라 **패키지 전체**가 필요하다(`pip install -e`가 `pyproject.toml`을 읽는다).
모델만 따로 두고 싶다면 `[ml] model_dir`을 모델 디렉터리로 직접 지정한다.

## 2. 파이썬 환경과 GPIO 스택

```sh
sudo apt update
sudo apt install -y espeak-ng libportaudio2 swig gcc  # TTS, 마이크, lgpio 소스 빌드 도구

cd ~/nuri/nuri-device
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[semantic,pi,voice]"

# GPIO 바인딩은 반드시 venv의 파이썬에 넣는다. apt의 python3-lgpio는 Bookworm의
# CPython 3.11용이라 3.12 venv에서는 import되지 않는다(--system-site-packages로도 안 됨).
uv pip install --python .venv/bin/python lgpio
.venv/bin/python -c "import gpiozero, lgpio; print('gpio ok')"   # 실패하면 GPIO 경로는 못 쓴다
```

`import lgpio`가 실패하면 다음 순서로 맞춘다.

- `uv pip install --python .venv/bin/python lgpio`를 실제로 돌렸는지 확인 (apt 설치만으로는 부족)
- 소스 빌드로 넘어갔다면 `sudo apt install swig gcc liblgpio-dev` 후 다시 설치
- 그래도 안 되면 시스템 파이썬(3.11)에 맞춘다: `sudo apt install python3-lgpio` +
  `uv venv --python 3.11 --system-site-packages .venv` (venv와 apt 확장의 CPython 버전이 같아야 한다)

- `.[semantic]`은 E5(`sentence-transformers`+`torch`, 약 1GB)를 넣는다.
- `.[pi]`는 `gpiozero`를 넣는다. Pi 5의 GPIO는 별도의 `lgpio` 바인딩이 필요하므로 위처럼 venv에 넣는다.
- `.[voice]`는 마이크·PCM 리샘플링·STT에 필요한 파이썬 패키지를 넣는다. `faster-whisper`의 모델 가중치는 별도이므로 미리 준비하고 `[audio] whisper_model`에 로컬 모델 디렉터리 경로를 지정한다.

## 3. 설정

`config.toml`에서 기존 프로토타입의 하드웨어를 아래와 같이 설정한다. 모델 경로와 핀은 실제 설치에 맞춘다.

```toml
[led]
backend = "rpi_gpio"
# 전시 1~16번 → BCM 핀. 실제 배선에 맞게 고친다.
rpi_pins = [17, 27, 22, 5, 6, 13, 19, 26, 21, 20, 16, 12, 25, 24, 23, 18]

[audio]
mic_backend = "sounddevice"
transcriber = "faster_whisper"
whisper_model = "/home/pi/nuri/whisper-model"  # 미리 준비한 모델 디렉터리 예시

[speaker]
backend = "espeak"               # sapi는 Windows 전용

[ml]
extractor = "e5"                 # torch 없이 가려면 "tfidf"
model_dir = "../nuri-mvp/models"
```

기존 단일 보드 프로토타입에서 USB 아두이노를 유지하면 `[led] backend = "arduino"`와
`data/floor1_leds.csv`를 쓴다. 기본 면담 데모의 A–D 보드에는 [실물 지도 연결](../README.md#실물-지도-연결) 절차를 따른다.

> GPIO를 쓸 때 `data/floor1_leds.csv`의 D2–D13/A0–A3는 **아두이노 핀 이름**이다. 파이에서는
> 의미가 없으므로 `rpi_pins`(BCM 번호)가 기준이 된다. 배선표를 파이 기준으로 다시 적어 두는 것을 권한다.

설정 후 `.venv/bin/python -m nuri_device doctor`를 실행해 `"led": {"backend": "rpi_gpio"}`가 나오는지
확인한다. 대신 `"라즈베리 GPIO를 열 수 없어 LED는 시뮬레이션 모드입니다"` 같은 note가 보이면 GPIO
백엔드가 안 잡힌 것이다(대부분 lgpio import 실패).

## 4. 실행

```sh
.venv/bin/python -m nuri_device doctor     # 백엔드·지표 수 확인
.venv/bin/python -m nuri_device serve --prototype   # http://127.0.0.1:8770
```

### 부팅 시 자동 실행 (systemd)

`/etc/systemd/system/nuri-device.service`

```ini
[Unit]
Description=Nuri Guide kiosk
After=network.target sound.target

[Service]
User=pi
WorkingDirectory=/home/pi/nuri/nuri-device
ExecStart=/home/pi/nuri/nuri-device/.venv/bin/python -m nuri_device serve --prototype
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

### 키오스크 화면

`/etc/xdg/autostart/nuri-kiosk.desktop` 또는 `~/.config/autostart/`에:

```ini
[Desktop Entry]
Type=Application
Name=Nuri Kiosk
Exec=chromium --kiosk --noerrdialogs --disable-infobars --app=http://127.0.0.1:8770/
```

## 5. 포팅 체크리스트

| 항목 | 랩탑(현재) | 파이 | 바꾸는 곳 |
|---|---|---|---|
| LED | 아두이노 우노 USB 시리얼 | GPIO 16핀 (또는 우노 유지) | `[led] backend`, `rpi_pins` |
| 마이크 | sounddevice | 동일 | 없음 (장치 이름만 다름) |
| STT | faster-whisper small | 동일 | 없음 |
| 스피커 | Windows SAPI | espeak-ng | `[speaker] backend` |
| 화면 | 브라우저 | 크로미움 키오스크 | 실행 스크립트 |
| ML | E5 + nuri-mvp | 동일 또는 tfidf | `[ml] extractor`, `model_dir` |

## 6. 아직 검증하지 않은 것

- Pi 실기에서의 GPIO 점등(이 세션에는 파이가 없다), 16핀 동시 구동 전류
- `uv pip install lgpio`가 Bookworm arm64 / CPython 3.12에 그대로 설치되는지 (휠이 없으면 위의 소스 빌드 경로)
- Pi에서의 E5·whisper 지연(랩탑 측정: E5 시작 약 20초, 세션 0.1초)
- USB 마이크/스피커의 ALSA 장치 이름과 기본 장치 설정

파이에서 기존 프로토타입을 검수할 때는 `doctor` → `led --exhibit 7 --state 1` → `serve --prototype` 순서로 확인한다.
