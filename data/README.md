# 데모 데이터와 출처

| 파일 | 내용 | 성격 |
|---|---|---|
| `demo_interview.json` | 데모 고정 질문과 흐름 버전 | 파일럿 v0.1을 키보드 입력에 맞춘 문구 |
| [`sangsangi.json`](sangsangi.json) | 순서 있는 영역 1·2위 → 상상이 ID·이름 20종 | **팀 확정, 데모에서 사용**. 이미지도 최종 2D 아트에서 잘라 앱에 포함 |
| [`demo_recommendations.json`](demo_recommendations.json) | 상상이 ID → 추천 활동 ID와 순서 | **시연용 임시 배정**, 모델과 별도로 수동 편집 |
| [`../../docs/arduino_wire_numbering.csv`](../../docs/arduino_wire_numbering.csv) | Arduino 4대의 전시 라벨·제목·핀 기록 | **실물 배선 원본**. 데모가 직접 읽는 파일은 아님 |
| [`floor1_leds.csv`](floor1_leds.csv) | 1층 전시 16곳의 배선·저항. 루트의 [`led_wiring_floor_1.csv`](../../led_wiring_floor_1.csv) 사본 | **실물 배선**, 기존 단일 보드 프로토타입 전용 |
| `indicator_bank.csv` | KICCE 지표 정의 59개(key·area·definition) | nuri-share 실험 데이터에서 생성 |
| `exhibits.json` | 16개 전시의 제목 + 영역 태그 + 한 줄 소개 | 제목만 실데이터, 태그·소개는 **임시** |
| `floor1_layout.json` | 지도 도식 위 16개 지점 좌표 (4×4) | **임시** (실제 도면 좌표 아님) |
| `personality_exhibits.json` | 기존 프로토타입의 유형 20종과 추천 전시·이유 | **임시**. 면담 데모의 확정 상상이 매핑과 무관 |

## 확정 상상이 매핑

[공식 20종 표와 최종 2D 이미지](../../docs/project-direction.md#확정-캐릭터-매핑)를 따릅니다. 영역 순서가 중요합니다. 예를 들어 `신체운동·건강 → 의사소통`은 `01 따라상상이`, 반대 순서는 `05 쫑긋상상이`입니다. 캐릭터 ID는 활동 ID나 LED 번호가 아닙니다.

`build_personality_map.py`는 기존 프로토타입의 `personality_exhibits.json`만 생성합니다. 데모의 `sangsangi.json`과 `demo_recommendations.json`을 덮어쓰지 않습니다. 추천 활동 ID와 `floor1_layout.json`의 지도 지점 ID는 `exhibits.json`을 기준으로 맞춥니다.

## 실물 지도 배선

- 원본 배선표는 반복되는 헤더로 4개 구간을 나눕니다. 전시 라벨은 구간 사이에서 중복될 수 있습니다. `A4(B1F)`나 `D11(2F)`처럼 다른 층 핀을 가리키는 표기와 `-(LED x)`도 있습니다. 구간 순서만으로 펌웨어 슬롯 A–D를 정하거나 괄호를 떼고 자동 변환하지 않습니다.
- 데모 실물 점등은 별도의 `[led] demo_wiring` CSV를 읽습니다. 열은 `activity_id,board,pin`이며 현재 앱에 있는 활동 ID, 실물에서 확인한 보드 슬롯 A–D, 채널 `D2`–`D13` 또는 `A0`–`A5`를 넣습니다. 같은 활동 ID나 같은 `(board,pin)`을 두 번 쓰면 앱이 시작되지 않습니다. LED가 없거나 아직 대조하지 않은 항목은 생략합니다. [실물 지도 연결 절차](../README.md#실물-지도-연결)를 따릅니다.

## 기존 프로토타입 데이터 생성

```sh
# 지표 은행: ../nuri-share 체크아웃의 로더를 그대로 호출한다 (런타임 의존성 아님)
python scripts/build_indicator_bank.py

# 기존 프로토타입의 임시 성격유형·추천 전시
python scripts/build_personality_map.py

# 단일 보드 v1 펌웨어 헤더: floor1_leds.csv가 바뀌면 다시 생성
python scripts/gen_pin_map.py
```

`indicator_bank.csv`는 `nuri-share/data/train.csv` + `val.csv`의 KICCE 행(정의가 있는 704행 중
572 + 132)에서 59개 지표를 뽑는다. 원천 CSV(`data/source/...kicce-scale...csv`)는 `label` 열에
공백 변형(`신체운동·건 강`)이 있어 nuri-share 로더가 거부하므로 쓰지 않는다.

## 공개 범위

KICCE 관찰척도·사례집 발췌 지표 정의와 `nuri-mvp` 모델 아티팩트는 과목·팀 범위 밖으로 공개하지 않는다.
