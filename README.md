# 누리 가이드 (nuri-device)

서울상상나라 1F 키오스크 프로토타입. 부모의 음성 설명 → 누리과정 영역 분석 → 성격유형 → 전시물 추천 →
지도 LED까지 한 번에 도는 장치 앱이다.

- **ML**: `nuri-mvp`(영역 점수) + `nuri-share`(지표 추출)를 그대로 사용한다.
- **지금 도는 곳**: 이 랩탑(마이크·스피커·화면) + 아두이노 우노(LED).
- **최종 도는 곳**: Raspberry Pi 5. 하드웨어 의존 코드는 `hardware/` 안에만 있고, `config.toml`로 구현을 고른다.

```
마이크 → STT → 문장별 지표 추출(nuri-share) ┐
                        장문 영역 점수(nuri-mvp) ┴→ 성격유형(1·2순위 영역, 20종)
                                                      → 전시 추천 → 화면 / LED / TTS
```

## 빠른 시작

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[semantic,dev]"
cp config.example.toml config.toml          # 필요하면 값 수정

.venv/Scripts/python -m nuri_device analyze --text "아이가 색종이를 오려 동물을 만들고, 만든 작품을 친구에게 설명했어요."
.venv/Scripts/python -m nuri_device serve    # http://127.0.0.1:8770
```

`.[semantic]`은 E5 지표 추출기(torch)를 포함한다. 무거운 환경에서는 `config.toml`의
`[ml] extractor = "tfidf"`로 두면 torch 없이 돈다.

음성 인식 기본값은 `whisper-ko` CLI(별도 프로세스)다. E5와 함께 한 프로세스에 들어가면 메모리를
많이 쓰기 때문이다. 파이썬 내부 실행을 원하면 `[audio] transcriber = "faster_whisper"`로 바꾼다.

스피커·마이크는 **이름으로** 고른다. 장치 인덱스는 열거할 때마다 바뀌어서, 인덱스로 고르면 이 랩탑에서
`Voicemeeter` 가상 케이블이나 디스플레이 오디오로 소리가 새는 일이 있었다. 자동 선택은 가상 장치와
디스플레이 오디오를 건너뛰고 실제 마이크·스피커를 찾는다. 직접 지정하려면 `[audio] input_device`,
`[speaker] output_device`에 이름 일부를 적는다.

## 하드웨어 없이 돌리기

`config.toml`에서 `[led] backend = "mock"`, `[audio] mic_backend = "none"`,
`[speaker] backend = "null"`로 두면 화면·파이프라인만으로 전체 흐름을 확인할 수 있다.
LED mock은 보낸 명령을 `runs/led-mock.jsonl`에 그대로 남긴다.

## 점검 스크립트

```sh
python -m nuri_device doctor                 # 선택된 백엔드·지표 수·대체 사유
python scripts/voice_loop_check.py           # TTS → 스피커 → 마이크 → 전사 → 분석
```

`voice_loop_check.py`는 한국어 문장을 스피커로 내보내고 같은 방에서 마이크로 받아 전사한 뒤,
키오스크와 같은 파이프라인에 넣는다. 결과 WAV와 `summary.json`은 `runs/voice-checks/`에 남는다.
`summary.json`의 `sequence_ratio`가 순서를 반영한 전사 일치도이고, `character_overlap`은 참고용이다.

화면 오른쪽 위 `소리 켜짐/꺼짐` 버튼으로 TTS만 끌 수 있다.

## 구성

| 경로 | 내용 |
|---|---|
| `src/nuri_device/` | `pipeline.py`(흐름), `ml/`(추출·점수·추천), `hardware/`(LED·마이크·스피커), `server/`(웹 UI) |
| `data/` | 1F 배선 CSV, 임시 지도 좌표, 전시 메타데이터, 성격유형 20종 매핑, 지표 은행 |
| `firmware/led_controller/` | 아두이노 우노 LED 펌웨어 (PlatformIO) |
| `docs/` | 아키텍처, 시리얼 프로토콜, 라즈베리 배포 |
| `runs/` | 세션 루프 로그(JSONL)와 LED 명령 기록 |

## 문서

- [docs/architecture.md](docs/architecture.md) — 하드웨어 경계와 교체 지점
- [docs/led-protocol.md](docs/led-protocol.md) — 시리얼 명령 규약
- [docs/pi-deployment.md](docs/pi-deployment.md) — 라즈베리 파이 5로 옮길 때 바꾸는 것

## 데이터 주의

KICCE 관찰척도·사례집에서 나온 지표 정의와 `nuri-mvp` 아티팩트는 팀·과목 범위 밖으로 공개하지 않는다.
전시 제목은 1F 배선 CSV의 실제 값이고, **영역 태그·성격유형·추천 이유는 프로토타입용 임시 데이터**다
(`data/README.md` 참고).
