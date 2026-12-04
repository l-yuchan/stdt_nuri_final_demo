# 데모 데이터와 출처

| 파일 | 내용 |
|---|---|
| [`demo_interview.json`](demo_interview.json) | 데모 면담의 고정 질문과 버전 |
| [`sangsangi.json`](sangsangi.json) | 순서 있는 누리 영역 1·2위 → 팀이 확정한 상상이 ID·이름 20종 |
| [`demo_recommendations.json`](demo_recommendations.json) | 상상이 ID마다 시연용 활동 후보 다섯 개 |
| [`exhibits.json`](exhibits.json) | 활동 ID·제목·층과 기존 프로토타입용 임시 영역 태그·소개 |
| [`../docs/arduino_wire_numbering.csv`](../docs/arduino_wire_numbering.csv) | Arduino 네 대의 전시 라벨·제목·핀 기록. 실물 대조용이며 앱이 직접 읽지 않음 |
| [`floor1_leds.csv`](floor1_leds.csv) | 기존 단일 보드 프로토타입용 1층 전시 16곳의 실물 배선과 저항 |
| [`floor1_layout.json`](floor1_layout.json) | 기존 프로토타입만 쓰는 임시 지도 도식 좌표 (실제 도면 아님) |
| [`indicator_bank.csv`](indicator_bank.csv) | 기존 프로토타입용 KICCE 지표 정의 59개 (key·area·definition) |
| [`personality_exhibits.json`](personality_exhibits.json) | 기존 프로토타입용 임시 유형 20종과 추천 전시. 데모 상상이 매핑과 무관 |

## 확정 상상이 매핑

영역 순서는 중요합니다. 예를 들어 `신체운동·건강 → 의사소통`은 `01 따라상상이`, 반대 순서는 `05 쫑긋상상이`입니다. 캐릭터 ID는 활동 ID나 LED 번호가 아니며, 활동 ID는 `exhibits.json`을 기준으로 맞춥니다. 캐릭터 그림과 티켓에 사용할 실루엣은 앱에 포함되어 있습니다.

## 실물 지도 배선

- 원본은 반복되는 헤더로 네 구간을 구분합니다. 전시 라벨은 구간 사이에서 중복될 수 있습니다. `A4(B1F)`나 `D11(2F)`처럼 다른 층 핀을 가리키는 표기와 `-(LED x)`도 있습니다. 구간 순서만으로 슬롯 A–D를 정하거나 괄호만 떼고 변환하지 않습니다.
- 앱에는 별도의 CSV를 등록합니다. 열은 `activity_id,board,pin`입니다. 앱의 활동 ID, 실물에서 확인한 슬롯 A–D, 채널 `D2`–`D13` 또는 `A0`–`A5`를 적습니다. 같은 활동 ID 또는 같은 `(board,pin)`을 반복하지 않습니다. LED가 없거나 실물에서 확인하지 못한 항목은 생략합니다. [실물 지도 연결](../README.md#실물-지도-연결)의 운영 절차를 따릅니다.

## 기존 프로토타입 데이터 생성

```sh
# 임시 유형·추천 전시 데이터
uv run --locked python scripts/build_personality_map.py

# 단일 보드 v1 펌웨어 헤더: floor1_leds.csv가 바뀌면 다시 생성
uv run --locked python scripts/gen_pin_map.py
```

`indicator_bank.csv`는 지표 정의가 있는 KICCE 관찰 자료에서 생성됐으며 이미 포함되어 있습니다. 원천 자료의 재배포 없이 기존 CSV를 사용합니다. 승인 범위 안에서 새 관찰 CSV가 제공된 경우, `group_id,label,item_text` 열을 준비하고 `uv run --locked python scripts/build_indicator_bank.py 관찰.csv`를 실행해 새 정의 은행을 생성할 수 있습니다. 기존 프로토타입 생성 스크립트는 데모의 질문, 상상이 매핑 또는 추천 활동을 바꾸지 않습니다.

KICCE 발췌 지표와 내장 모델은 과목·팀 범위 밖으로 공개하지 않습니다.
