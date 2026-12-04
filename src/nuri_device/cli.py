"""Command line entry points: analyze one text, run the kiosk, probe devices."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from nuri_device.config import load_config

if TYPE_CHECKING:
    from collections.abc import Sequence


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _analyze(args: argparse.Namespace) -> int:
    from nuri_device.pipeline import Pipeline

    if args.file:
        text = Path(args.file).read_text(encoding="utf-8")
    elif args.text:
        text = args.text
    else:
        text = sys.stdin.read()
    pipeline = Pipeline.build(load_config())
    result = pipeline.analyze(text, speak=not args.no_speak)
    _print(result)
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    config = load_config(args.config)
    host = args.host or config.server.host
    port = args.port or config.server.port
    if args.prototype:
        from nuri_device.server.app import create_app

        app = create_app(config)
    else:
        from nuri_device.server.demo import create_demo_app

        app = create_demo_app(config)
    print(f"누리 가이드: http://{host}:{port}/")
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


def _led(args: argparse.Namespace) -> int:
    from nuri_device.hardware import build_hardware

    hardware = build_hardware(load_config())
    if args.clear:
        hardware.led.clear()
    else:
        hardware.led.apply({args.exhibit: args.state})
    _print(hardware.led.status())
    return 0


def _stt(args: argparse.Namespace) -> int:
    from nuri_device.hardware import build_hardware

    hardware = build_hardware(load_config())
    text = hardware.transcriber.transcribe(Path(args.file))
    print(text)
    return 0


def _doctor(_args: argparse.Namespace) -> int:
    from nuri_device.hardware import build_hardware
    from nuri_device.ml import IndicatorBank

    config = load_config()
    hardware = build_hardware(config)
    bank = IndicatorBank.from_csv(config.bank_path)
    _print(
        {
            "led": hardware.led.status(),
            "microphone": hardware.microphone.name if hardware.microphone else "none",
            "transcriber": hardware.transcriber.name,
            "speaker": hardware.speaker.name,
            "indicator_count": len(bank),
            "indicators_per_area": bank.per_area_count(),
            "model_dir": str(config.ml.model_dir),
            "notes": hardware.notes,
        }
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and dispatch one command."""
    parser = argparse.ArgumentParser(prog="nuri-device", description="누리 가이드 장치 앱")
    sub = parser.add_subparsers(dest="command", required=True)

    analyze = sub.add_parser("analyze", help="설명 텍스트 하나를 분석한다")
    analyze.add_argument("--text")
    analyze.add_argument("--file")
    analyze.add_argument("--no-speak", action="store_true")
    analyze.set_defaults(func=_analyze)

    serve = sub.add_parser("serve", help="키오스크 웹 서버를 띄운다")
    serve.add_argument("--host")
    serve.add_argument("--config", type=Path, help="사용할 TOML 설정 파일")
    serve.add_argument("--port", type=int)
    serve.add_argument("--prototype", action="store_true", help="기존 단일 입력 프로토타입")
    serve.set_defaults(func=_serve)

    led = sub.add_parser("led", help="LED를 직접 켜고 끈다")
    led.add_argument("--exhibit", type=int, default=1)
    led.add_argument("--state", type=int, choices=[0, 1, 2], default=1)
    led.add_argument("--clear", action="store_true")
    led.set_defaults(func=_led)

    stt = sub.add_parser("stt", help="WAV 파일을 전사한다")
    stt.add_argument("--file", required=True)
    stt.set_defaults(func=_stt)

    doctor = sub.add_parser("doctor", help="선택된 하드웨어와 모델을 점검한다")
    doctor.set_defaults(func=_doctor)

    args = parser.parse_args(argv)
    if args.command == "serve" and args.config is not None and not args.config.is_file():
        parser.error(f"설정 파일을 찾을 수 없습니다: {args.config}")
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
