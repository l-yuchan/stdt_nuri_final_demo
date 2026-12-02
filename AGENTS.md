# AGENTS.md — 누리 가이드 저장소 작업 안내

## 명령

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[semantic,dev]"   # Windows
uv pip install --python .venv/bin/python -e ".[semantic,dev]"           # Linux/Pi

.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check .
.venv/Scripts/python.exe -m nuri_device doctor
.venv/Scripts/python.exe -m nuri_device analyze --text "..."
.venv/Scripts/python.exe -m nuri_device serve            # http://127.0.0.1:8770
pio run -d firmware/led_controller                       # 펌웨어 빌드
```

## 지켜야 할 경계

- `hardware/` 밖에서 `serial`, `sounddevice`, `gpiozero`, `winsound`, SAPI를 직접 부르지 않는다.
  파이프라인은 `hardware/base.py`의 프로토콜만 본다.
- 파이프라인은 장치가 무엇인지 묻지 않는다. 선택은 `config.py`와 `config.toml`이 한다.
- 펌웨어 핀은 `data/floor1_leds.csv`에서 생성한다. `include/pin_map.h`를 손으로 고치지 않는다.
- 지표 정의 은행(`data/indicator_bank.csv`)은 `scripts/build_indicator_bank.py`로만 만든다.
- `nuri-mvp`(점수)와 `nuri-share`(지표 연결 방식)의 검증 수치를 서비스 성능처럼 쓰지 않는다.
  지표 연결은 후보(24% 수준)이고, 영역 순위는 검증된 판단이 아니다.

## 검증

- 바뀐 동작에 테스트를 붙인다. 모델·장치를 실제로 부르지 않는 단위 테스트는 `tests/conftest.py`의
  `config` 픽스처(mock LED, 무음, tfidf)를 쓴다.
- 화면을 바꾸면 브라우저에서 실제로 띄워 확인한다(데스크톱 1440×900, 모바일 420×900).
- 하드웨어가 없을 때는 mock으로 내려가고 `notes`에 남는다. 이 동작을 깨지 않는다.

## 임시 데이터

`data/personality_exhibits.json`, `data/floor1_layout.json`, `exhibits.json`의 영역 태그·소개는
프로토타입용 임시 값이다. 팀이 확정한 상상이 표는 전체 작업 폴더의 `docs/project-direction.md`를 따른다. 캐릭터 매핑을 갱신할 때는 `scripts/build_personality_map.py`와 생성 JSON을 함께 변경한다. 전시 제목과 번호는 실데이터이고 활동 배정은 별도다.
