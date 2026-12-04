# 데모 데이터와 출처

| 파일 | 내용 |
|---|---|
| [`demo_interview.json`](demo_interview.json) | 데모 면담의 고정 질문과 버전 |
| [`sangsangi.json`](sangsangi.json) | 순서 있는 누리 영역 1·2위 → 팀이 확정한 상상이 ID·이름 20종 |
| [`demo_recommendations.json`](demo_recommendations.json) | 상상이 ID마다 시연용 활동 후보 다섯 개. 각 숫자는 `demo_exhibits.json`의 `id` |
| [`demo_exhibits.json`](demo_exhibits.json) | [팀의 엑셀 `전체 목록`](../docs/상상나라_프로그램_번호목록_피규어색.xlsx) 기준 62개 프로그램. 지하 1층 17개, 1층 20개, 2층 9개, 3층 16개 |
| [`exhibits.json`](exhibits.json) | 기존 단일 보드 프로토타입 전용 목록과 임시 영역 태그·소개 |
| [`../docs/arduino_wire_numbering.csv`](../docs/arduino_wire_numbering.csv) | Arduino 네 대의 전시 라벨·제목·핀 기록. 실물 대조용이며 앱이 직접 읽지 않음 |
| [`demo_led_wiring.csv`](demo_led_wiring.csv) | LED Tester v1.1의 배선을 앱 활동 ID와 A–D 보드 슬롯에 연결한 기본 라우팅 |
| [`floor1_leds.csv`](floor1_leds.csv) | 기존 단일 보드 프로토타입용 1층 전시 16곳의 실물 배선과 저항 |
| [`floor1_layout.json`](floor1_layout.json) | 기존 프로토타입만 쓰는 임시 지도 도식 좌표 (실제 도면 아님) |
| [`indicator_bank.csv`](indicator_bank.csv) | 기존 프로토타입용 KICCE 지표 정의 59개 (key·area·definition) |
| [`personality_exhibits.json`](personality_exhibits.json) | 기존 프로토타입용 임시 유형 20종과 추천 전시. 데모 상상이 매핑과 무관 |

## 확정 상상이 매핑

영역 순서는 중요합니다. 예를 들어 `신체운동·건강 → 의사소통`은 `01 따라상상이`, 반대 순서는 `05 쫑긋상상이`입니다. 캐릭터 ID는 활동 ID나 LED 번호가 아닙니다. 캐릭터 그림과 티켓에 사용할 실루엣은 앱에 포함되어 있습니다.

## 전체 프로그램 목록

`demo_exhibits.json`의 `program_id`와 `number`는 엑셀의 ID와 층별 번호입니다. `floor`의 `-1`은 지하 1층입니다. 전시관, 비고, 피규어 색도 원문대로 보존했습니다. 작품명이 미확인된 항목은 원문의 임시 제목을 유지합니다.

추천과 배선 CSV는 별도의 숫자 `id`를 씁니다. 기존 1–16은 동일한 프로그램(`3F-01`–`3F-16`)을 계속 가리킵니다. 기존 시연용 추천 순서는 유지되지만 티켓에는 실제 층인 **3층**이 표시됩니다.

## 실물 지도 배선

- 앱은 `demo_led_wiring.csv`를 자동으로 읽습니다. 열은 `activity_id,board,pin`이며 슬롯은 A=지하 1층, B=1층, C=2층, D=3층입니다. `pin`은 `D2`–`D13` 또는 `A0`–`A5`입니다. 하나의 활동 ID 또는 하나의 `(board,pin)`을 중복 사용할 수 없습니다.
- Tester의 실제 제어 보드 기준으로 연결합니다. 격려 배달원은 지하 1층 A4, 우주 퀴즈는 2층 D11, 1층 도면 P19·P20은 각각 3층 A4·A5입니다. 1층 `다 같이, 안녕!`은 LED가 없어 제외했습니다. [실물 지도 연결](../README.md#실물-지도-연결)을 참고하세요.

## 기존 프로토타입 데이터 생성

```sh
# 임시 유형·추천 전시 데이터
uv run --locked python scripts/build_personality_map.py

# 단일 보드 v1 펌웨어 헤더: floor1_leds.csv가 바뀌면 다시 생성
uv run --locked python scripts/gen_pin_map.py
```

`indicator_bank.csv`는 지표 정의가 있는 KICCE 관찰 자료에서 생성됐으며 이미 포함되어 있습니다. 원천 자료의 재배포 없이 기존 CSV를 사용합니다. 승인 범위 안에서 새 관찰 CSV가 제공된 경우, `group_id,label,item_text` 열을 준비하고 `uv run --locked python scripts/build_indicator_bank.py 관찰.csv`를 실행해 새 정의 은행을 생성할 수 있습니다. 기존 프로토타입 생성 스크립트는 데모의 질문, 상상이 매핑 또는 추천 활동을 바꾸지 않습니다.

KICCE 발췌 지표와 내장 모델은 과목·팀 범위 밖으로 공개하지 않습니다.
