"""Hear the device talk to itself: TTS out of the speaker, back in through the mic.

This is the voice path check that needs no human speaker. It synthesizes one
Korean sentence, plays it aloud, records the room with the default microphone,
transcribes the recording with the configured recognizer, and then runs the
transcript through the same pipeline the kiosk uses. Everything is written to
``runs/voice-checks/<timestamp>/``:

    tts.wav       what the speaker said
    heard.wav     what the microphone captured
    summary.json  transcript, character overlap, and the analysis result

Usage:
    python scripts/voice_loop_check.py [--text "..."] [--keep-silence]
"""

from __future__ import annotations

import argparse
import difflib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from nuri_device.config import load_config
from nuri_device.hardware.audio_in import SoundDeviceMicrophone
from nuri_device.hardware.audio_out import SapiSpeaker, detect_speaker
from nuri_device.hardware.factory import build_transcriber
from nuri_device.pipeline import Pipeline

DEFAULT_TEXT = (
    "아이가 색종이를 오려 동물을 만들고, 만든 작품을 친구에게 자랑스럽게 설명했어요. "
    "물감을 섞어 새로운 색을 만들며 오래 놀았습니다."
)


def overlap_ratio(reference: str, heard: str) -> float:
    """Share of reference characters that also appear in the transcript."""
    reference_chars = [char for char in reference if not char.isspace()]
    heard_chars = {char for char in heard if not char.isspace()}
    if not reference_chars:
        return 0.0
    hits = sum(1 for char in reference_chars if char in heard_chars)
    return round(hits / len(reference_chars), 3)


def sequence_ratio(reference: str, heard: str) -> float:
    """Order-sensitive similarity, which is the honest transcription measure."""
    return round(difflib.SequenceMatcher(None, reference, heard).ratio(), 3)


def main() -> None:
    """Run the speaker-to-microphone loop check and write its artifacts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    config = load_config()
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
    out_dir = args.out or config.runs_dir / "voice-checks" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    speaker = (
        SapiSpeaker(out_dir, device=config.speaker.output_device)
        if config.speaker.backend in {"auto", "sapi"}
        else detect_speaker(out_dir, config.speaker.output_device)
    )
    microphone = SoundDeviceMicrophone(
        out_dir,
        sample_rate=config.audio.sample_rate,
        max_seconds=config.audio.max_seconds,
        device=config.audio.input_device,
    )
    transcriber = build_transcriber(config)
    # 파이프라인을 먼저 만든다: E5 로딩이 가장 무거우므로 전사 모델과 같이 뜨면
    # Windows 페이징 파일이 부족해지는 경우가 있다.
    pipeline = Pipeline.build(config)

    print("[1/4] 녹음 시작 → 스피커로 발화")
    microphone.start()
    time.sleep(0.4)
    tts_path = speaker.speak(args.text)
    time.sleep(0.6)
    heard_path = microphone.stop()
    print(f"      tts={tts_path} heard={heard_path}")

    print("[2/4] 전사")
    transcript = transcriber.transcribe(heard_path)
    print(f"      {transcript}")

    print("[3/4] 파이프라인")
    result = pipeline.analyze(transcript, source="voice-loop", speak=False)

    summary = {
        "ts": stamp,
        "spoken": args.text,
        "transcript": transcript,
        "character_overlap": overlap_ratio(args.text, transcript),
        "sequence_ratio": sequence_ratio(args.text, transcript),
        "tts_wav": str(tts_path),
        "heard_wav": str(heard_path),
        "transcriber": transcriber.name,
        "personality": result["personality"],
        "primary_exhibit": result["recommendation"]["primary"],
        "led": result["led"],
        "timings_ms": result["timings_ms"],
        "notes": result["notes"],
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[4/4] {out_dir / 'summary.json'}")
    print(
        json.dumps(
            {key: summary[key] for key in ("transcript", "character_overlap", "sequence_ratio")},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
