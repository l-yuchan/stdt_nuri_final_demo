# 아키텍처 — 하드웨어 경계와 교체 지점

먼저 현재 면담 데모의 운영 모드를 설명하고, 이어서 **기존 단일 입력 프로토타입**의 하드웨어 경계를 정리한다. 면담·확정 상상이·인쇄·QR 재표시의 전체 맥락은 [프로젝트 방향](../../docs/project-direction.md)을 본다.

## 면담 데모 운영 모드

기본 환경은 `uv sync --locked`로 설치하며 `voice` 없이 키보드로 진행할 수 있다. 녹음이 꺼져 있으면 질문 화면에 마이크 조작이 나오지 않는다. 마이크와 STT를 켜거나 음성 루프를 사용하기 전에는 `uv sync --locked --extra voice`로 설치하고, 선택한 STT의 [로컬 모델과 실행 환경](../README.md#음성-입력-준비)을 준비한다.

답변은 질문 순서대로 모아 `nuri-mvp`에 한 번 전달한다. `server/demo.py`가 영역 1·2위로 **확정 상상이**를 선택한 뒤, 별도의 임시 추천표에서 활동을 고른다. 화면과 영수증은 같은 결과를 사용하고, QR 다시 보기는 저장된 결과를 불러오므로 모델을 다시 호출하지 않는다. [데이터 목록](../data/README.md) 참조.

지도는 기본적으로 소프트웨어로 표시하며 이 모드에는 운영자 USB 패널이 없다. `[led] backend = "arduino"`에서는 `hardware/led_map.py`가 등록된 활동 배선을 A–D 슬롯으로 나눈다. 일부 보드가 응답하지 않아도 화면 결과를 유지하며 해당 보드 상태를 미확인 또는 미연결로 표시한다. [원본 배선표와 앱 입력의 차이](../data/README.md#실물-지도-배선)를 참고한다.

## 기존 프로토타입 흐름

```
[마이크] sounddevice → WAV → 설정된 한국어 STT → 설명 텍스트
    ├→ Extractor: 문장 → 지표 후보 → 화면·로그용 evidence
    └→ Scorer (nuri-mvp): 설명 → 5개 영역 순위
           → TypeMapper: 1·2위 → 임시 유형
           → ExhibitMapper: 유형 → 추천 전시 1 + 함께 2
               ├→ Display: 웹 UI의 1F 지도
               ├→ LedOutput: 실제 출력 명령 또는 mock
               └→ Speaker: 결과 한 문장 TTS
    분석 및 출력 정보 → runs/sessions.jsonl
```

아래 계층·장애 처리·로그·검증 기록은 기존 단일 입력 프로토타입 기준이다.

## 계층

| 계층 | 모듈 | 아는 것 | 모르는 것 |
|---|---|---|---|
| 설정 | `config.py` | TOML·경로·선택된 백엔드 이름 | 장치 종류 |
| 도메인 | `ml/` | 지표 정의, 영역, 유형 매핑 | 시리얼, GPIO, 사운드 |
| 오케스트레이션 | `pipeline.py` | 위 둘 + 아래 인터페이스 | 구현 클래스 |
| 하드웨어 | `hardware/` | pyserial, sounddevice, SAPI, gpiozero | 파이프라인 규칙 |
| 표면 | `server/` | HTTP, 정적 파일 | 하드웨어 |

`pipeline.py`는 `LedOutput`, `Microphone`, `Transcriber`, `Speaker` 프로토콜만 본다.
`pyserial`은 Arduino LED 어댑터와 USB 포트 설정 라우터에서 사용하므로 기본 의존성이다. `sounddevice`는 `voice` 추가 의존성으로, 마이크 수집과 Windows WAV 재생 경로에서 불러온다.

## 왜 이렇게 나눴나

- 랩탑이 추론을 담당하고 아두이노 우노는 USB 시리얼로 지도 LED를 제어한다.
- Raspberry Pi 5 이식은 선택 사항이다. 별도 추론 보드는 최종 요구가 아니다.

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

이 로그는 기존 프로토타입의 실행 기록이며, 현재 같은 입력에 대한 비ML 기준선 출력이나 전사 지연을 포함하지 않는다. 또한 전사문을 그대로 남기므로 참여자 자료를 받기 전 승인 범위에 맞는 수집·로그 정책을 적용한다. [파일럿 계획](../../docs/pilot-interview.md#3-기록과-라벨링) 참조.

## 기존 프로토타입 검증 기록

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
