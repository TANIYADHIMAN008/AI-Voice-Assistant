
#!/usr/bin/env python3
"""
Step 6 - The Step 5 voice agent with better STT and TTS
=======================================================

    Mic -> STT (google | openai | deepgram)
        -> LLM (Gemini or another configured provider)
        -> TTS (pyttsx3 | gtts | elevenlabs)
        -> Speaker

Reuses the Step 5 agent:
- Conversation memory
- System prompt
- LLM integration
- Latency measurement

Only the listening and speaking components are replaced.

Examples:
    python better_agent.py
    python better_agent.py --stt google --tts gtts
    python better_agent.py --stt openai --tts elevenlabs
    python better_agent.py --stt deepgram --tts elevenlabs
    python better_agent.py --lang hi
    python better_agent.py --text --mute

Run different provider combinations and compare their latency summaries.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import providers
from providers import sr, stt, tts


# ---------------------------------------------------------------------------
# Import Step 5 modules
# ---------------------------------------------------------------------------

# Step 5 contains the LLM integration and voice-agent implementation.
# Keep step5_llm_voice_agent and step6_better_stt_tts
# next to each other inside the repository root.

STEP5_DIR = (
    Path(__file__).resolve().parents[1] / "step5_llm_voice_agent"
)

if not STEP5_DIR.is_dir():
    raise SystemExit(
        f"Step 5 folder not found: {STEP5_DIR}\n"
        "Make sure step5_llm_voice_agent/ is next to "
        "step6_better_stt_tts/."
    )

sys.path.insert(0, str(STEP5_DIR))

try:
    import llm
    import llm_agent

    from llm_agent import Heard, LLMVoiceAgent

except ImportError as exc:
    raise SystemExit(
        f"Could not import Step 5 modules: {exc}\n"
        "Check step5_llm_voice_agent/ and its dependencies."
    ) from exc


# ---------------------------------------------------------------------------
# Speech-to-text integration
# ---------------------------------------------------------------------------

def make_provider_listener(
    mic,
    recognizer: sr.Recognizer,
    provider: providers.STTProvider,
    language: str,
    timeout: float,
    phrase_limit: float,
) -> Callable[[], Heard]:
    """
    Record one speech phrase and send it to the selected STT provider.

    The microphone is opened separately for every turn so that the
    assistant does not accidentally record its own spoken response.
    """

    def listen() -> Heard:
        with mic as source:
            audio = recognizer.listen(
                source,
                timeout=timeout,
                phrase_time_limit=phrase_limit,
            )

        speech_end = time.perf_counter()

        text = provider.transcribe(audio, language)

        return Heard(
            text,
            recognizer.pause_threshold,
            speech_end,
            time.perf_counter(),
        )

    return listen


# ---------------------------------------------------------------------------
# Text-to-speech integration
# ---------------------------------------------------------------------------

def make_provider_speaker(
    provider: providers.TTSProvider | None,
    play: Callable[[bytes, str], None] = providers.play_bytes,
) -> Callable[[str, Callable[[], None]], None]:
    """
    Create a speaker function compatible with the Step 5 agent.

    Audio is synthesized first. The on_start callback is triggered
    immediately before playback so the agent can measure TTS latency.

    If provider=None, speech is muted.
    """

    def speak(
        text: str,
        on_start: Callable[[], None],
    ) -> None:

        if provider is None:
            on_start()
            return

        language = tts.detect_language(text)

        audio, extension = provider.synthesize(
            text,
            language,
        )

        on_start()

        play(audio, extension)

    return speak


# ---------------------------------------------------------------------------
# Command-line arguments
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:

    parser = argparse.ArgumentParser(
        description="Voice agent with selectable STT and TTS services."
    )

    parser.add_argument(
        "--stt",
        choices=("auto",) + providers.STT_NAMES,
        default="auto",
        help=(
            "Speech-to-text service. "
            "Auto selects OpenAI, then Deepgram, then Google."
        ),
    )

    parser.add_argument(
        "--tts",
        choices=("auto",) + providers.TTS_NAMES,
        default="auto",
        help=(
            "Text-to-speech service. "
            "Auto selects ElevenLabs when a key is available, "
            "otherwise gTTS."
        ),
    )

    parser.add_argument(
        "--lang",
        default="en",
        help="Language you speak: en (default) or hi.",
    )

    parser.add_argument(
        "--provider",
        choices=tuple(llm.DEFAULT_MODELS),
        default=None,
        help="LLM provider configured in Step 5.",
    )

    parser.add_argument(
        "--model",
        default=None,
        help="LLM model name.",
    )

    parser.add_argument(
        "--history",
        type=int,
        default=10,
        metavar="N",
        help="Number of conversation messages to remember.",
    )

    parser.add_argument(
        "--max-tokens",
        type=int,
        default=150,
    )

    parser.add_argument(
        "--name",
        default="Mitra",
        help="Assistant name.",
    )

    parser.add_argument(
        "--log",
        type=Path,
        metavar="CSV",
        help="Save conversation turns and timings to a CSV file.",
    )

    parser.add_argument(
        "--text",
        action="store_true",
        help="Use typed input instead of a microphone.",
    )

    parser.add_argument(
        "--mute",
        action="store_true",
        help="Do not speak assistant replies.",
    )

    parser.add_argument(
        "--device",
        type=int,
        default=None,
        help="Microphone device index.",
    )

    parser.add_argument(
        "--calibrate",
        type=float,
        default=1.0,
        help="Background-noise calibration duration in seconds.",
    )

    parser.add_argument(
        "--fixed-threshold",
        type=int,
        default=None,
        metavar="N",
        help="Fixed microphone energy threshold.",
    )

    parser.add_argument(
        "--pause",
        type=float,
        default=0.8,
        help="Silence duration that ends a speech phrase.",
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=10,
        help="Maximum wait for speech to begin.",
    )

    parser.add_argument(
        "--phrase-limit",
        type=float,
        default=15,
        help="Maximum duration of one speech phrase.",
    )

    parser.add_argument(
        "--max-errors",
        type=int,
        default=5,
        help="Maximum consecutive errors before stopping.",
    )

    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable detailed logging.",
    )

    return parser


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:

    # Ensure Hindi and other Unicode text displays correctly in terminals.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(
                encoding="utf-8",
                errors="replace",
            )
        except (AttributeError, ValueError):
            pass

    args = build_parser().parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    if not args.verbose:
        logging.getLogger("tts").setLevel(logging.ERROR)

    try:
        # Load environment variables from the Step 6 .env file.
        providers.load_env()

        # Reuse the Step 5 LLM configuration.
        # The Gemini API key is checked before opening the microphone.
        settings = llm.load_settings(
            args.provider,
            args.model,
        )

        client = llm.make_client(
            settings,
            max_tokens=args.max_tokens,
        )

        # Create the selected speech providers.
        stt_provider = (
            None
            if args.text
            else providers.make_stt(args.stt)
        )

        tts_provider = (
            None
            if args.mute
            else providers.make_tts(args.tts)
        )

        print(
            f"STT: {stt_provider.label if stt_provider else 'typed'}"
            f" | LLM: {settings.provider}/{settings.model}"
            f" | TTS: {tts_provider.label if tts_provider else 'muted'}"
        )

        # ---------------------------------------------------------------
        # Input configuration
        # ---------------------------------------------------------------

        if args.text:

            listen = llm_agent.make_text_listener()

        else:

            recognizer = stt.make_recognizer(
                args.fixed_threshold,
                args.pause,
            )

            mic = llm_agent.open_microphone(
                args.device,
            )

            with mic as source:

                print(
                    f"Calibrating for background noise "
                    f"({args.calibrate}s) - stay quiet..."
                )

                recognizer.adjust_for_ambient_noise(
                    source,
                    duration=args.calibrate,
                )

            print("Ready. Say 'exit' or press Ctrl+C to stop.")

            listen = make_provider_listener(
                mic,
                recognizer,
                stt_provider,
                args.lang,
                args.timeout,
                args.phrase_limit,
            )

        # ---------------------------------------------------------------
        # Build the Step 5 voice agent with new STT/TTS providers
        # ---------------------------------------------------------------

        agent = LLMVoiceAgent(
            listen=listen,
            speak=make_provider_speaker(tts_provider),
            client=client,
            conversation=llm.Conversation(args.history),
            system_prompt=lambda: llm.build_system_prompt(
                llm.DEFAULT_SYSTEM_PROMPT,
                args.name,
                datetime.now(),
            ),
            lang=args.lang,
            name=args.name,
            max_errors=args.max_errors,
            text_mode=args.text,
            log_path=args.log,
        )

        return agent.run()

    except (
        llm.LLMError,
        stt.STTError,
        tts.TTSError,
        OSError,
    ) as exc:

        print(
            f"[error] {exc}",
            file=sys.stderr,
        )

        return 1

    except KeyboardInterrupt:

        print("\nBye!")

        return 0


if __name__ == "__main__":
    sys.exit(main())
