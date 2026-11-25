# 데이터 출처와 임시 값 구분

| 파일 | 내용 | 성격 |
|---|---|---|
| `floor1_leds.csv` | 1F 전시 16곳의 배선(전시 번호·제목·핀·저항). 루트의 `led_wiring_floor_1.csv` 사본 | **실데이터** |
| `indicator_bank.csv` | KICCE 지표 정의 59개(key·area·definition) | nuri-share 실험 데이터에서 생성 |
| `exhibits.json` | 16개 전시의 제목 + 영역 태그 + 한 줄 소개 | 제목만 실데이터, 태그·소개는 **임시** |
| `floor1_layout.json` | 지도 도식 위 16개 지점 좌표 (4×4) | **임시** (실제 도면 좌표 아님) |
| `personality_exhibits.json` | 성격유형 20종과 추천 전시·이유 | **전부 임시** |

임시 값은 화면과 로그에서 그대로 쓰이지만, 팀이 공식 매핑을 정하면 해당 JSON만 교체하면 된다.
도면 좌표가 확정되면 `floor1_layout.json`의 `viewBox`와 `spots[].x/y`만 바꾸면 지도가 따라온다.

## 생성 절차

```sh
# 지표 은행: ../nuri-share 체크아웃의 로더를 그대로 호출한다 (런타임 의존성 아님)
python scripts/build_indicator_bank.py

# 성격유형 20종: 규칙(우세 영역 1·2순위)으로 JSON을 다시 만든다
python scripts/build_personality_map.py

# 펌웨어 핀 헤더: CSV가 바뀌면 반드시 다시 생성 (테스트가 불일치를 잡는다)
python scripts/gen_pin_map.py
```

`indicator_bank.csv`는 `nuri-share/data/train.csv` + `val.csv`의 KICCE 행(정의가 있는 704행 중
572 + 132)에서 59개 지표를 뽑는다. 원천 CSV(`data/source/...kicce-scale...csv`)는 `label` 열에
공백 변형(`신체운동·건 강`)이 있어 nuri-share 로더가 거부하므로 쓰지 않는다.

## 공개 범위

KICCE 관찰척도·사례집 발췌 지표 정의와 `nuri-mvp` 모델 아티팩트는 과목·팀 범위 밖으로 공개하지 않는다.
