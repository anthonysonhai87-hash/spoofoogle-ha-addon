"""Synchronous bridge from Spoofoogle's decoded Mini PCM to Home Assistant Assist.

No Cast path is implemented here. Captured mono PCM is submitted to the
configured HA Assist pipeline; the pipeline's TTS response is normalized to
24 kHz mono WAV for the native S3 encoder.
"""
from __future__ import annotations

import array
import asyncio
import os
import subprocess
import sys
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientError, WSMsgType

HA_URL = os.environ.get("SPOOFOOGLE_HA_URL", "http://supervisor/core").rstrip("/")
HA_WS_URL = HA_URL.replace("http://", "ws://", 1).replace("https://", "wss://", 1) + "/api/websocket"
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
PIPELINE_ID = os.environ.get("ADDON_PIPELINE_ID", "").strip()
MAX_AUDIO_BYTES = 12 * 1024 * 1024
MAX_TTS_BYTES = 16 * 1024 * 1024


class AssistError(RuntimeError):
    """The configured HA Assist pipeline could not complete this voice turn."""


def float_pcm_to_s16le(samples) -> bytes:
    """Convert mono float PCM in [-1, 1] to signed 16-bit little-endian PCM."""
    values = array.array("h")
    for sample in samples:
        value = float(sample)
        if value > 1.0:
            value = 1.0
        elif value < -1.0:
            value = -1.0
        values.append(int(value * 32767.0) if value >= 0 else int(value * 32768.0))
    if not values:
        raise AssistError("Captured audio is empty")
    if values.itemsize != 2:
        raise AssistError("Host does not provide 16-bit PCM samples")
    if sys.byteorder != "little":
        values.byteswap()
    return values.tobytes()


async def _connect(session: ClientSession):
    ws = await session.ws_connect(HA_WS_URL, heartbeat=25, timeout=180)
    greeting = await ws.receive_json(timeout=10)
    if greeting.get("type") != "auth_required":
        await ws.close()
        raise AssistError("Unexpected Home Assistant WebSocket greeting")
    await ws.send_json({"type": "auth", "access_token": SUPERVISOR_TOKEN})
    auth = await ws.receive_json(timeout=10)
    if auth.get("type") != "auth_ok":
        await ws.close()
        raise AssistError("Home Assistant authentication failed")
    return ws


async def _download_tts(session: ClientSession, url: str) -> bytes:
    parsed = urlsplit(url)
    if not parsed.path.startswith("/api/tts_proxy/"):
        raise AssistError("Assist returned an unexpected TTS URL")
    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
    async with session.get(HA_URL + parsed.path, headers=headers, timeout=45) as response:
        if response.status != 200:
            raise AssistError(f"Could not retrieve HA TTS audio (HTTP {response.status})")
        data = await response.read()
        if not data or len(data) > MAX_TTS_BYTES:
            raise AssistError("HA TTS audio is empty or exceeds the size limit")
        return data


async def _assist(pcm: bytes, sample_rate: int, conversation_id: str | None):
    if not SUPERVISOR_TOKEN:
        raise AssistError("Supervisor token is unavailable")
    if not PIPELINE_ID:
        raise AssistError("No Assist pipeline is configured")
    if sample_rate not in (16000, 24000, 48000) or not pcm or len(pcm) % 2:
        raise AssistError("Invalid mono PCM16 input")
    if len(pcm) > MAX_AUDIO_BYTES:
        raise AssistError("Captured audio exceeds the 12 MB limit")

    timeout = __import__("aiohttp").ClientTimeout(total=210)
    async with ClientSession(timeout=timeout) as session:
        ws = await _connect(session)
        try:
            run_id = 71
            message = {
                "id": run_id,
                "type": "assist_pipeline/run",
                "start_stage": "stt",
                "end_stage": "tts",
                "pipeline": PIPELINE_ID,
                "input": {"sample_rate": sample_rate},
                "timeout": 180,
            }
            if conversation_id:
                message["conversation_id"] = conversation_id
            await ws.send_json(message)

            accepted = False
            handler_id = None
            audio_sent = False
            transcript = ""
            response_text = ""
            returned_conversation_id = conversation_id
            tts_url = None

            while True:
                incoming = await ws.receive(timeout=185)
                if incoming.type == WSMsgType.ERROR:
                    raise AssistError("Home Assistant Assist WebSocket failed")
                if incoming.type in (WSMsgType.CLOSED, WSMsgType.CLOSE):
                    raise AssistError("Home Assistant closed the Assist connection")
                if incoming.type != WSMsgType.TEXT:
                    continue
                try:
                    event_message = incoming.json()
                except Exception as err:
                    raise AssistError("Invalid Assist event") from err

                if event_message.get("type") == "result" and event_message.get("id") == run_id:
                    if not event_message.get("success"):
                        detail = (event_message.get("error") or {}).get("message")
                        raise AssistError(detail or "Assist rejected the voice request")
                    accepted = True
                    if handler_id is not None and not audio_sent:
                        for offset in range(0, len(pcm), 64 * 1024):
                            await ws.send_bytes(bytes([handler_id]) + pcm[offset:offset + 64 * 1024])
                        await ws.send_bytes(bytes([handler_id]))
                        audio_sent = True
                    continue

                if event_message.get("type") != "event":
                    continue
                event = event_message.get("event") or {}
                kind = event.get("type")
                data = event.get("data") or {}

                if kind in ("run-start", "stt-start"):
                    runner = data.get("runner_data") or {}
                    if runner.get("stt_binary_handler_id") is not None:
                        handler_id = int(runner["stt_binary_handler_id"])
                    if kind == "run-start":
                        initial_tts = data.get("tts_output") or {}
                        if isinstance(initial_tts, dict):
                            tts_url = initial_tts.get("url") or tts_url
                elif kind == "stt-end":
                    transcript = str((data.get("stt_output") or {}).get("text") or "").strip()
                elif kind == "intent-end":
                    intent = data.get("intent_output") or {}
                    returned_conversation_id = intent.get("conversation_id") or returned_conversation_id
                    response = intent.get("response") or {}
                    speech = response.get("speech") or {}
                    plain = speech.get("plain") or {}
                    response_text = str(plain.get("speech") or "").strip()
                    if not response_text:
                        ssml = (speech.get("ssml") or {}).get("speech")
                        if isinstance(ssml, str):
                            import html
                            import re
                            response_text = html.unescape(re.sub(r"<[^>]*>", "", ssml)).strip()
                elif kind == "tts-end":
                    output = data.get("tts_output") or {}
                    if isinstance(output, dict):
                        tts_url = output.get("url") or tts_url
                    tts_url = data.get("url") or tts_url
                elif kind == "error":
                    raise AssistError(data.get("message") or data.get("code") or "Assist pipeline error")
                elif kind == "run-end":
                    break

                if accepted and handler_id is not None and not audio_sent:
                    for offset in range(0, len(pcm), 64 * 1024):
                        await ws.send_bytes(bytes([handler_id]) + pcm[offset:offset + 64 * 1024])
                    await ws.send_bytes(bytes([handler_id]))
                    audio_sent = True

            if not audio_sent:
                raise AssistError("Assist did not expose an STT audio handler")
            if not transcript:
                raise AssistError("Assist completed without a transcript")
            if not tts_url:
                raise AssistError("Assist completed without a TTS audio URL")
        finally:
            await ws.close()

        audio = await _download_tts(session, tts_url)
        return {
            "transcript": transcript,
            "text": response_text,
            "conversation_id": returned_conversation_id,
            "tts_audio": audio,
        }


def _to_native_wav(audio: bytes) -> bytes:
    """Decode HA's configured TTS format and normalize for native_s3_speaker."""
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", "pipe:0", "-vn", "-ac", "1", "-ar", "24000",
        "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
    ]
    try:
        completed = subprocess.run(
            command, input=audio, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=35, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        raise AssistError("Could not decode HA TTS audio") from err
    wav = completed.stdout
    if completed.returncode or len(wav) <= 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise AssistError("HA TTS audio could not be converted to native WAV")
    return wav


def process_pcm(samples, sample_rate: int = 16000, conversation_id: str | None = None):
    """Blocking adapter used by the upstream synchronous native-engine worker."""
    pcm = float_pcm_to_s16le(samples)
    result = asyncio.run(_assist(pcm, sample_rate, conversation_id))
    result["wav_audio"] = _to_native_wav(result.pop("tts_audio"))
    return result
