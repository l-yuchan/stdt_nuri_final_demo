# 라즈베리 파이 5로 옮기기

이 저장소는 지금 랩탑에서 돈다. 파이로 옮길 때 바뀌는 것은 **하드웨어 구현과 설정**뿐이고,
ML·화면·판정 규칙은 손대지 않는다. 아래는 그 순서다.

## 0. 준비물

- Raspberry Pi 5 (8GB 권장), 64비트 Raspberry Pi OS (Bookworm)
- 1F 지도용 LED 16개 + 330Ω 저항 16개 (전시당 1개; Pi의 3.3V 핀에서 직접 16개를 켜면 전류가 부족하므로
  외부 5V + 트랜지스터/모스펫 드라이버 권장, GND 공통)
- USB 마이크, 3.5mm/USB 스피커(또는 HDMI 오디오), 모니터

## 1. 코드와 모델

```sh
# 랩탑에서
rsync -a --exclude .venv --exclude .pio --exclude runs \
  nuri-device/ pi@raspberrypi:~/nuri/
rsync -a nuri-mvp/models pi@raspberrypi:~/nuri-mvp/
```

`nuri-mvp` 패키지도 필요하다. `pyproject.toml`이 `../nuri-mvp`를 경로 의존성으로 보므로
`~/nuri/nuri-device` 옆에 `~/nuri/nuri-mvp`가 있어야 한다. 모델만 복사하려면 `[ml] model_dir`을
그 경로로 지정한다.

## 2. 파이썬 환경

```sh
cd ~/nuri/nuri-device
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[semantic]"
# torch가 무거우면 E5를 포기하고:
uv pip install --python .venv/bin/python -e .
```

- E5(`sentence-transformers` + `torch`)는 약 1GB다. 파이 5 8GB에서는 돌지만 첫 로드가 느리다.
- torch 없이 가려면 `[ml] extractor = "tfidf"`로 두면 된다. 지표 연결 품질은 떨어지고(실험 기준
  R@1 19.7% vs E5 24.2%), 시작은 훨씬 가볍다.
- `faster-whisper`는 CTranslate2 ARM64 휠로 CPU(int8)에서 돈다. 모델은 첫 실행 때
  `~/.cache/huggingface`에 받아 두면 이후 오프라인으로 돈다.

## 3. 설정

`config.toml`에서 세 줄만 바꾼다.

```toml
[led]
backend = "rpi_gpio"
# 전시 1~16번 → BCM 핀. 실제 배선에 맞게 고친다.
rpi_pins = [17, 27, 22, 5, 6, 13, 19, 26, 21, 20, 16, 12, 25, 24, 23, 18]

[audio]
mic_backend = "sounddevice"

[speaker]
backend = "espeak"          # sudo apt install espeak-ng
```

`[ml] model_dir`은 파이에서의 실제 경로로 맞춘다. USB 아두이노를 그대로 쓰는 구성이라면
`[led] backend = "arduino"`만 두면 되고, 이때 핀 배선은 `data/floor1_leds.csv`를 그대로 쓴다.

> GPIO를 쓸 때 `data/floor1_leds.csv`의 D2–D13/A0–A3는 **아두이노 핀 이름**이다. 파이에서는
> 의미가 없으므로 `rpi_pins`(BCM 번호)가 기준이 된다. 배선표를 파이 기준으로 다시 적어 두는 것을 권한다.

## 4. 실행

```sh
.venv/bin/python -m nuri_device doctor     # 백엔드·지표 수 확인
.venv/bin/python -m nuri_device serve      # http://127.0.0.1:8770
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
ExecStart=/home/pi/nuri/nuri-device/.venv/bin/python -m nuri_device serve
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
- Pi에서의 E5·whisper 지연(랩탑 측정: E5 시작 약 20초, 세션 0.1초)
- USB 마이크/스피커의 ALSA 장치 이름과 기본 장치 설정

랩탑에서 검증한 것만 신뢰하고, 파이에서 `doctor` → `led --exhibit 7 --state 1` → `serve` 순서로
하나씩 확인하는 것을 권한다.
