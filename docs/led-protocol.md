# 1F 지도 LED 프로토콜

호스트(랩탑·라즈베리)는 USB 시리얼로 아두이노 우노에 줄 단위 ASCII 명령을 보낸다.
펌웨어는 `firmware/led_controller/`, 호스트 쪽은 `src/nuri_device/hardware/led_arduino.py`다.

현재 면담 데모의 Arduino는 [4보드 v2](#데모-지도-4보드-v2)를 사용합니다. 기존 `serve --prototype`과 `led` CLI에서 Arduino를 선택하면 아래의 단일 보드 v1을 사용합니다.

## 단일 보드 v1 배선

- [`data/floor1_leds.csv`](../data/floor1_leds.csv)는 **v1 전용** 배선표다. 전시 1–16번이 D2–D13, A0–A3에 1:1로 붙고 저항은 330Ω.
- 펌웨어 헤더 `include/pin_map.h`는 이 CSV에서 생성한다(`scripts/gen_pin_map.py`). 손으로 고치지 않는다.
  테스트가 CSV와 헤더의 불일치를 잡는다.
- 전시 번호와 핀의 대응이 바뀌면 CSV를 고치고 스크립트를 다시 돌린 뒤 업로드한다.

## 시리얼

| 항목 | 값 |
|---|---|
| 보레이트 | 115200 |
| 인코딩 | ASCII, 줄바꿈 `\n` (CR도 허용) |
| 보드 부팅 | `READY led-controller 1f v1` |
| 응답 대기 | 호스트 2초, 초과 시 오류 |

## 명령

| 명령 | 의미 | 응답 |
|---|---|---|
| `P` | 살아 있는지 확인 | `PONG led-controller 1f v1` |
| `C` | 전체 소등 | `OK C` |
| `S <전시번호> <0\|1\|2>` | 한 전시 상태 설정. `0` 소등, `1` 점등, `2` 0.5초 점멸 | `OK S <번호> <상태>` |
| `Q` | 전체 상태 조회 | `Q 1:0 2:1 3:0 ... 16:2` |

오류는 `ERR ...`로 돌아온다. 호스트는 `ERR`를 예외로 바꿔 로그에 남기고, 세션 자체는 계속 진행한다.

호스트는 **`OK <보낸 명령>` 전체를 비교**한다. 앞선 명령의 응답이 늦게 도착해도 그것을 이번 명령의
승인으로 받아들이지 않고, 같은 명령을 다시 보낸다(최대 3회). 그렇지 않으면 보드에 켜지지 않은
전시를 호스트만 켜진 것으로 기록하게 된다.

## 동작 규칙

- `apply()`는 먼저 `C`로 전부 끄고, 0이 아닌 전시만 `S`로 켠다. 이전 세션의 불이 남지 않는다.
- 점멸은 보드에서 처리한다(`millis()` 기준 500ms). 호스트가 타이머를 돌리지 않는다.
- 추천 1순위는 점등(1), 2·3순위는 점멸(2)이다. 값은 `config.toml`의 `primary_state`,
  `secondary_state`로 바꿀 수 있다.

## 업로드와 점검

```sh
pio run -d firmware/led_controller                          # 빌드만
pio run -d firmware/led_controller -t upload --upload-port COM24
python -m nuri_device doctor                                 # 선택된 백엔드와 지표 수
python -m nuri_device led --exhibit 7 --state 1               # 7번 점등
python -m nuri_device led --clear                             # 전체 소등
```

포트를 고정하려면 `config.toml`의 `[led] serial_port = "COM24"`처럼 적는다. `auto`는
USB VID `0x2341`(Arduino) 포트를 찾는다.

## 문제 해결

| 증상 | 확인 |
|---|---|
| `no Arduino serial port found` | USB 연결, 장치 관리자의 COM 번호, 다른 프로그램이 포트를 잡고 있는지 |
| 업로드가 안 됨 | `pio device list`로 포트 확인, 부트로더 리셋이 필요한 보드인지 확인 |
| 명령은 가는데 불이 안 들어옴 | CSV의 핀과 실제 점퍼 위치, LED 극성, 330Ω 저항 |
| 일부만 켜짐 | A0–A3는 아날로그 핀 이름 그대로 디지털 출력으로 쓴다. 배선이 D번호로 되어 있지 않은지 확인 |

## 데모 지도: 4보드 v2

데모는 A–D에 각각 `demo_a`, `demo_b`, `demo_c`, `demo_d` 환경을 사용합니다. `uno` 환경은 위의 단일 보드 프로토타입용입니다. 두 환경의 `S` 번호는 의미가 다르므로 펌웨어를 섞어 쓰지 않습니다.

| 명령 | v2 의미 |
|---|---|
| `P` | `PONG led-controller A v2` 같은 정확한 응답으로 보드 슬롯 확인 |
| `S <채널> <0\|1\|2>` | Uno 디지털 번호로 상태 설정(`D2`–`D13` = 2–13, `A0`–`A5` = 14–19). `OK S <채널> <상태>` 응답 |
| `Q` | `Q 2:0 ... 19:0` 형식으로 채널 상태 확인. 유효한 `Q`·`S`는 15초 소등 타이머를 갱신 |
| `C` | 이전에 설정한 모든 채널을 소등하고 `OK C` 반환 |

보드 ID와 v2 응답이 맞기 전에는 점등 명령을 보내지 않습니다. 포트가 바뀌면 운영자 설정에서 재배정합니다. [4대 원본 배선표](../../docs/arduino_wire_numbering.csv)는 펌웨어 채널 목록이나 앱의 라우팅 CSV와 다릅니다. 활동·실물 슬롯·핀을 확인해 앱에 등록하는 절차는 [실물 지도 연결](../README.md#실물-지도-연결)을 따릅니다.
