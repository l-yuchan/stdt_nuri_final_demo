# 아키텍처 — 하드웨어 경계와 교체 지점

이 앱의 목적은 하나다. 부모의 말을 듣고, 아이의 누리 영역 성향을 읽고, 1F 지도에 불을 켠다.
그 목적을 유지한 채 장치만 바꿀 수 있도록, 하드웨어를 만지는 코드는 `src/nuri_device/hardware/`
안에만 둔다.

## 흐름

```
[마이크] sounddevice ─▶ WAV ─▶ faster-whisper ─▶ 설명 텍스트
                                                   │
                     ┌─────────────────────────────┴─────────────────────────────┐
                     ▼                                                           ▼
      Extractor (nuri-share 방식)                                    Scorer (nuri-mvp)
      문장 → 지표 정의 59개 중 후보 3개                              장문 → 5개 영역 확률
                     └─────────────────────────────┬─────────────────────────────┘
                                                   ▼
                              TypeMapper: 1순위·2순위 영역 → 20종 성격유형
                                                   ▼
                              ExhibitMapper: 유형 → 추천 전시 1 + 함께 2
                                  ├── Display: 웹 UI의 1F 지도(SVG)
                                  ├── LedOutput: 지도 LED (1 = 점등, 2 = 점멸)
                                  └── Speaker: 결과 한 문장 TTS
                                                   ▼
                              runs/sessions.jsonl (입력·판정·출력·지연 기록)
```

## 계층

| 계층 | 모듈 | 아는 것 | 모르는 것 |
|---|---|---|---|
| 설정 | `config.py` | TOML·경로·선택된 백엔드 이름 | 장치 종류 |
| 도메인 | `ml/` | 지표 정의, 영역, 유형 매핑 | 시리얼, GPIO, 사운드 |
| 오케스트레이션 | `pipeline.py` | 위 둘 + 아래 인터페이스 | 구현 클래스 |
| 하드웨어 | `hardware/` | pyserial, sounddevice, SAPI, gpiozero | 파이프라인 규칙 |
| 표면 | `server/` | HTTP, 정적 파일 | 하드웨어 |

`pipeline.py`는 `LedOutput`, `Microphone`, `Transcriber`, `Speaker` 프로토콜만 본다.
`import serial`은 `hardware/led_arduino.py`에만, `import sounddevice`는 `hardware/audio_in.py`에만 있다.

## 왜 이렇게 나눴나

- **지금**: 아두이노 우노(USB 시리얼), 랩탑 마이크·스피커·브라우저.
- **나중**: 라즈베리 파이 5에서 GPIO 직결 LED, 같은 마이크/스피커 API, 크로미움 키오스크.
- 바뀌는 것은 `config.toml`의 세 줄(`[led] backend`, `[speaker] backend`, `[audio] mic_backend`)과
  새 구현 클래스 하나다. 파이프라인·화면·ML은 그대로 둔다.

## 실패를 다루는 방식

- 보드가 없으면 `build_hardware`가 mock으로 내려가고, 이유를 `notes`에 남긴다. 화면 지도는 계속 돈다.
- 세션 중 LED·스피커가 실패해도 분석 결과는 유지하고 `notes`에 남긴다 (`pipeline.analyze`).
- 모델이 없으면 `AreaScorer` 생성에서 바로 실패한다. 이건 조용히 넘기면 안 되는 오류다.
- E5를 못 쓰면 추출기가 char TF-IDF로 자동 전환하고 이름(`tfidf:char_wb-2-5`)을 결과에 남긴다.

## 루프 로그

`runs/sessions.jsonl` 한 줄에 세션 하나가 들어간다.

| 필드 | 의미 |
|---|---|
| `source` | `text` / `voice` / `voice-loop` |
| `text`, `segments` | 정규화된 입력과 문장 분절 |
| `evidence` | 문장별 지표 후보(정의·영역·유사도) |
| `scores` | nuri-mvp 원본 페이로드(영역 확률·신뢰도·모델 메타) |
| `personality` | 유형 key·이름·1·2순위 영역·추천 근거 |
| `recommendation` | 추천 1순위와 함께 가 볼 전시 |
| `led.states` | 실제로 보낸 전시별 상태 |
| `timings_ms` | 추출·점수·LED·발화·전체 |
| `notes` | 대체된 하드웨어와 실패 이유 |

이 파일이 ACDT의 `Measure` 증거다. 같은 입력을 비ML 규칙과 비교하려면 이 로그에 기준선 필드를
추가하면 되고, 파이프라인 구조는 바꾸지 않아도 된다.

## 검증 상태

| 항목 | 상태 |
|---|---|
| 펌웨어 빌드 (`pio run`) | 통과 (RAM 13.7%, Flash 11.7%) |
| 호스트↔펌웨어 프로토콜 | 테스트의 펌웨어 에뮬레이터로 왕복 검증 (실보드 미연결) |
| 텍스트 → 추천 → LED(모의) | 실서버 `POST /api/analyze`로 검증 |
| 화면 | 실제 브라우저에서 지도 점등·확률 막대·근거 표시 확인 |
| 음성 경로 | TTS → 랩탑 스피커 → 마이크 → 전사 → 파이프라인 (순서 민감 일치 0.86, 문자 일치 0.93) |
| 라즈베리 GPIO | 코드만 존재, 실기 미검증 |

### 장치 선택에서 배운 것

Windows의 PortAudio 장치 인덱스는 조회할 때마다 순서가 달라진다. 같은 번호가 어느 때는 Realtek
스피커, 어느 때는 Voicemeeter 가상 입력을 가리키며, 증상은 "재생은 성공했는데 마이크에 아무것도
안 들린다"었다. 그래서 장치는 **이름**으로 고르고, 재생 직전에 현재 인덱스로 다시 해석한다
(`pick_output_device` → `_resolve_index`, 마이크도 같은 방식).
