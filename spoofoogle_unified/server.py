import base64
import binascii
import hmac
import logging
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web, ClientSession, ClientError, WSMsgType

HOST = "0.0.0.0"
PORT = 8101
HA_URL = "http://supervisor/core"
HA_WS_URL = "ws://supervisor/core/api/websocket"
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
API_KEY = os.environ.get("ADDON_API_KEY", "")
DEFAULT_AGENT_ID = os.environ.get("ADDON_AGENT_ID", "").strip()
DEFAULT_TTS_ENTITY_ID = os.environ.get("ADDON_TTS_ENTITY_ID", "tts.wyoming_vietnamese_2").strip()
DEFAULT_LANGUAGE = os.environ.get("ADDON_LANGUAGE", "vi").strip() or "vi"
DEFAULT_PIPELINE_ID = os.environ.get("ADDON_PIPELINE_ID", "").strip()
LOG_LEVEL = os.environ.get("ADDON_LOG_LEVEL", "info").upper()
CAST_ENTITY_ID = os.environ.get("ADDON_CAST_ENTITY_ID", "").strip()
CAST_MEDIA_BASE_URL = os.environ.get("ADDON_CAST_MEDIA_BASE_URL", "http://192.168.1.21:8101").rstrip("/")
_AUDIO_CACHE = {}

logging.basicConfig(level=getattr(logging, LOG_LEVEL, logging.INFO),
                    format="%(asctime)s %(levelname)s %(message)s")
_LOGGER = logging.getLogger("spoofoogle_ha")


@web.middleware
async def api_auth(request, handler):
    if request.path in ("/health", "/voice") or request.path.startswith("/api/audio/"):
        return await handler(request)
    supplied = request.headers.get("X-API-Key", "")
    if not API_KEY or not hmac.compare_digest(supplied, API_KEY):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    return await handler(request)


async def _ha_websocket(session):
    ws = await session.ws_connect(HA_WS_URL, heartbeat=30, timeout=300)
    greeting = await ws.receive_json(timeout=10)
    if greeting.get("type") != "auth_required":
        await ws.close()
        raise RuntimeError("Unexpected Home Assistant WebSocket greeting")
    await ws.send_json({"type": "auth", "access_token": SUPERVISOR_TOKEN})
    auth = await ws.receive_json(timeout=10)
    if auth.get("type") != "auth_ok":
        await ws.close()
        raise RuntimeError("Home Assistant WebSocket authentication failed")
    return ws


async def _pipeline_list(session):
    ws = await _ha_websocket(session)
    try:
        await ws.send_json({"id": 1, "type": "assist_pipeline/pipeline/list"})
        message = await ws.receive_json(timeout=15)
        if not message.get("success"):
            raise RuntimeError(message.get("error", {}).get("message", "Could not list Assist pipelines"))
        result = message.get("result") or {}
        return result.get("pipelines", []), result.get("preferred_pipeline")
    finally:
        await ws.close()


async def voice_page(_request):
    return web.FileResponse("/app/voice.html")


async def cached_audio(request):
    """Serve one short-lived TTS response to the configured Cast receiver."""
    token = request.match_info.get("token", "")
    item = _AUDIO_CACHE.get(token)
    if not item or item["expires_at"] < time.time():
        raise web.HTTPNotFound()
    return web.Response(body=item["audio"], content_type=item["mime_type"],
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

async def _cast_audio_to_speaker(session, audio, mime_type, entity_id):
    target_entity = str(entity_id or CAST_ENTITY_ID).strip()
    if not target_entity:
        return {"requested": True, "command_sent": False, "error": "Set cast_entity_id in add-on Configuration."}
    if not CAST_MEDIA_BASE_URL.startswith(("http://", "https://")):
        return {"requested": True, "command_sent": False, "error": "cast_media_base_url must start with http:// or https://"}
    now = time.time()
    for key in [key for key, value in _AUDIO_CACHE.items() if value["expires_at"] < now]:
        _AUDIO_CACHE.pop(key, None)
    token = secrets.token_urlsafe(24)
    _AUDIO_CACHE[token] = {"audio": audio, "mime_type": mime_type, "expires_at": now + 180}
    media_url = f"{CAST_MEDIA_BASE_URL}/api/audio/{token}"
    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}", "Content-Type": "application/json"}
    try:
        async with session.post(f"{HA_URL}/api/services/media_player/play_media", headers=headers,
                                json={"entity_id": target_entity, "media_content_id": media_url,
                                      "media_content_type": "music", "announce": True}, timeout=20) as response:
            body = await response.json(content_type=None)
            if response.status >= 400:
                _AUDIO_CACHE.pop(token, None)
                return {"requested": True, "played": False, "error": f"HA media_player HTTP {response.status}", "details": body}
    except (ClientError, TimeoutError) as err:
        _AUDIO_CACHE.pop(token, None)
        return {"requested": True, "played": False, "error": str(err)}
    return {"requested": True, "command_sent": True, "entity_id": target_entity, "media_url_expires_in": 180}

async def set_nestmini_alias(request):
    """Set a stable, human-readable Home Assistant entity name for the known Nest Mini."""
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"}, status=503)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Request body must be valid JSON"}, status=400)
    entity_id = str((payload or {}).get("entity_id", "")).strip() if isinstance(payload, dict) else ""
    if entity_id != "media_player.nestmini0920":
        return web.json_response({"ok": False, "error": "Only media_player.nestmini0920 is allowed"}, status=400)
    try:
        async with ClientSession() as session:
            ws = await _ha_websocket(session)
            try:
                await ws.send_json({
                    "id": 77,
                    "type": "config/entity_registry/update",
                    "entity_id": entity_id,
                    "name": "Google Nest Mini",
                })
                result = await ws.receive_json(timeout=15)
                if result.get("id") != 77 or not result.get("success"):
                    details = result.get("error", {}).get("message", "Home Assistant rejected entity rename")
                    return web.json_response({"ok": False, "error": details}, status=502)
            finally:
                await ws.close()
        return web.json_response({
            "ok": True,
            "entity_id": entity_id,
            "new_name": "Google Nest Mini",
            "note": "Entity ID is unchanged; Home Assistant display name was updated.",
        })
    except (ClientError, TimeoutError, RuntimeError, ValueError) as err:
        _LOGGER.exception("Could not update Google Nest Mini entity name")
        return web.json_response({"ok": False, "error": str(err)}, status=502)


async def media_players(_request):
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"}, status=503)
    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
    try:
        async with ClientSession() as session:
            async with session.get(f"{HA_URL}/api/states", headers=headers, timeout=15) as response:
                if response.status != 200:
                    return web.json_response({"ok": False, "error": "Could not read Home Assistant states"}, status=502)
                states = await response.json(content_type=None)
        players = [{"entity_id": item.get("entity_id"),
                    "name": (item.get("attributes") or {}).get("friendly_name") or item.get("entity_id"),
                    "state": item.get("state")}
                   for item in states if isinstance(item, dict)
                   and str(item.get("entity_id", "")).startswith("media_player.")
                   and item.get("state") not in ("unavailable", "unknown")]
        return web.json_response({"ok": True, "media_players": players})
    except (ClientError, TimeoutError, ValueError) as err:
        return web.json_response({"ok": False, "error": str(err)}, status=502)


async def player_control(request):
    """Run a bounded Home Assistant media_player command for an existing player."""
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"}, status=503)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Request body must be valid JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "JSON body must be an object"}, status=400)

    entity_id = str(payload.get("entity_id", "")).strip()
    action = str(payload.get("action", "")).strip().lower()
    services = {
        "play": ("media_play", {}),
        "pause": ("media_pause", {}),
        "stop": ("media_stop", {}),
        "next": ("media_next_track", {}),
        "previous": ("media_previous_track", {}),
        "volume_up": ("volume_up", {}),
        "volume_down": ("volume_down", {}),
        "turn_on": ("turn_on", {}),
        "turn_off": ("turn_off", {}),
    }
    if action == "volume_set":
        try:
            volume = float(payload.get("volume"))
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "volume_set requires volume from 0 to 1"}, status=400)
        if not 0.0 <= volume <= 1.0:
            return web.json_response({"ok": False, "error": "volume must be between 0 and 1"}, status=400)
        service, data = "volume_set", {"volume_level": volume}
    elif action in services:
        service, data = services[action]
    else:
        return web.json_response({"ok": False, "error": "Unsupported action",
                                  "allowed_actions": sorted(list(services) + ["volume_set"])}, status=400)

    if not entity_id.startswith("media_player.") or len(entity_id) > 200:
        return web.json_response({"ok": False, "error": "A valid media_player entity_id is required"}, status=400)
    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}", "Content-Type": "application/json"}
    try:
        async with ClientSession() as session:
            async with session.get(f"{HA_URL}/api/states/{entity_id}", headers=headers, timeout=10) as response:
                if response.status == 404:
                    return web.json_response({"ok": False, "error": "Media player entity was not found",
                                              "entity_id": entity_id}, status=404)
                if response.status != 200:
                    return web.json_response({"ok": False, "error": "Could not verify media player entity",
                                              "status": response.status}, status=502)
                current = await response.json(content_type=None)
            if current.get("state") in ("unavailable", "unknown"):
                return web.json_response({"ok": False, "error": "Media player is unavailable",
                                          "entity_id": entity_id, "state": current.get("state")}, status=409)
            service_data = {"entity_id": entity_id, **data}
            async with session.post(f"{HA_URL}/api/services/media_player/{service}",
                                    headers=headers, json=service_data, timeout=20) as response:
                body_text = await response.text()
                if response.status >= 400:
                    try:
                        details = __import__("json").loads(body_text) if body_text.strip() else None
                    except ValueError:
                        details = body_text[:1000]
                    return web.json_response({"ok": False, "error": "Home Assistant rejected media player command",
                                              "status": response.status, "details": details}, status=502)
        return web.json_response({"ok": True, "entity_id": entity_id, "action": action,
                                  "service": f"media_player.{service}",
                                  "volume": data.get("volume_level"),
                                  "command_accepted": True,
                                  "playback_confirmed": False})
    except (ClientError, TimeoutError, ValueError) as err:
        _LOGGER.exception("Media player control failed")
        return web.json_response({"ok": False, "error": str(err)}, status=502)


async def health(_request):
    ha_connected = False
    ha_status = None
    if SUPERVISOR_TOKEN:
        headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
        try:
            async with ClientSession() as session:
                async with session.get(f"{HA_URL}/api/", headers=headers, timeout=5) as response:
                    ha_status = response.status
                    ha_connected = response.status == 200
        except (ClientError, TimeoutError):
            _LOGGER.warning("Health check could not reach Home Assistant API")
    return web.json_response({
        "ok": ha_connected and bool(DEFAULT_AGENT_ID),
        "service": "spoofoogle-unified",
        "mode": "ha-assist-bridge-preflight",
        "ha_connected": ha_connected,
        "ha_status": ha_status,
        "agent_configured": bool(DEFAULT_AGENT_ID),
        "agent_id": DEFAULT_AGENT_ID or None,
        "pipeline_id": DEFAULT_PIPELINE_ID or None,
    })


async def pipelines(_request):
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"}, status=503)
    try:
        timeout = __import__("aiohttp").ClientTimeout(total=20)
        async with ClientSession(timeout=timeout) as session:
            items, preferred = await _pipeline_list(session)
        return web.json_response({
            "ok": True,
            "preferred_pipeline": preferred,
            "pipelines": items,
        })
    except Exception as err:
        _LOGGER.exception("Could not list Home Assistant Assist pipelines")
        return web.json_response({"ok": False, "error": "Could not list Assist pipelines",
                                  "details": str(err)}, status=502)


def _extract_speech(intent_data):
    if not isinstance(intent_data, dict):
        return ""
    response = intent_data.get("response", intent_data)
    if not isinstance(response, dict):
        return ""
    speech = response.get("speech", {})
    if not isinstance(speech, dict):
        return ""
    plain = speech.get("plain", {})
    return plain.get("speech", "") if isinstance(plain, dict) else ""


async def _download_tts(session, url):
    if not isinstance(url, str) or not url:
        raise RuntimeError("Assist pipeline completed without a TTS audio URL")
    parsed = urlsplit(url)
    path = parsed.path if parsed.scheme else url.split("?", 1)[0]
    if not path.startswith("/api/tts_proxy/"):
        raise RuntimeError("Home Assistant returned an unexpected TTS URL")
    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
    async with session.get(f"{HA_URL}{path}", headers=headers, timeout=60) as response:
        if response.status != 200:
            raise RuntimeError(f"Could not download TTS audio (HTTP {response.status})")
        audio = await response.read()
        if not audio or len(audio) > 16 * 1024 * 1024:
            raise RuntimeError("TTS audio is empty or exceeds the 16 MB limit")
        return audio, response.headers.get("Content-Type", "audio/mpeg").split(";", 1)[0]


async def assist(request):
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"}, status=503)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Request body must be valid JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "JSON body must be an object"}, status=400)

    encoded = payload.get("audio_base64")
    if not isinstance(encoded, str) or not encoded:
        return web.json_response({"ok": False, "error": "Missing required field: audio_base64"}, status=400)
    try:
        pcm = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return web.json_response({"ok": False, "error": "audio_base64 is not valid Base64"}, status=400)

    sample_rate = payload.get("sample_rate", 16000)
    if type(sample_rate) is not int or sample_rate not in (16000, 24000, 48000):
        return web.json_response({"ok": False, "error": "sample_rate must be 16000, 24000, or 48000"}, status=400)
    if not pcm or len(pcm) % 2:
        return web.json_response({"ok": False, "error": "Audio must be non-empty 16-bit mono PCM"}, status=400)
    if len(pcm) > 12 * 1024 * 1024:
        return web.json_response({"ok": False, "error": "Audio exceeds the 12 MB limit"}, status=413)

    pipeline_id = str(payload.get("pipeline_id") or DEFAULT_PIPELINE_ID).strip()
    conversation_id = payload.get("conversation_id")
    device_id = payload.get("device_id")
    timeout_seconds = payload.get("timeout", 120)
    if type(timeout_seconds) not in (int, float) or not 10 <= timeout_seconds <= 300:
        return web.json_response({"ok": False, "error": "timeout must be between 10 and 300 seconds"}, status=400)

    run_id = 2
    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
    result_data = {}
    transcript = ""
    response_text = ""
    tts_url = None
    used_pipeline = pipeline_id or None

    try:
        timeout = __import__("aiohttp").ClientTimeout(total=timeout_seconds + 30)
        async with ClientSession(timeout=timeout) as session:
            ws = await _ha_websocket(session)
            try:
                run_message = {
                    "id": run_id,
                    "type": "assist_pipeline/run",
                    "start_stage": "stt",
                    "end_stage": "tts",
                    "input": {"sample_rate": sample_rate},
                    "timeout": timeout_seconds,
                }
                if pipeline_id:
                    run_message["pipeline"] = pipeline_id
                if isinstance(conversation_id, str) and conversation_id.strip():
                    run_message["conversation_id"] = conversation_id.strip()
                if isinstance(device_id, str) and device_id.strip():
                    run_message["device_id"] = device_id.strip()
                await ws.send_json(run_message)

                handler_id = None
                run_accepted = False
                audio_sent = False
                while True:
                    message = await ws.receive_json(timeout=timeout_seconds)
                    if message.get("type") == "result" and message.get("id") == run_id:
                        if not message.get("success"):
                            error = message.get("error") or {}
                            raise RuntimeError(error.get("message", "Assist pipeline rejected the request"))
                        run_accepted = True
                        continue

                    if message.get("type") != "event":
                        continue
                    event = message.get("event") or {}
                    event_type = event.get("type")
                    data = event.get("data") or {}

                    if event_type == "run-start":
                        used_pipeline = data.get("pipeline", used_pipeline)
                        runner = data.get("runner_data") or {}
                        if runner.get("stt_binary_handler_id") is not None:
                            handler_id = int(runner["stt_binary_handler_id"])
                        # Home Assistant includes the initial TTS URL in run-start data.
                        initial_tts = data.get("tts_output") or {}
                        if isinstance(initial_tts, dict):
                            tts_url = initial_tts.get("url") or tts_url
                    elif event_type == "stt-start":
                        runner = data.get("runner_data") or {}
                        if runner.get("stt_binary_handler_id") is not None:
                            handler_id = int(runner["stt_binary_handler_id"])
                    elif event_type == "error":
                        raise RuntimeError(data.get("message") or data.get("code") or "Assist pipeline error")
                    elif event_type == "stt-end":
                        stt = data.get("stt_output") or {}
                        transcript = str(stt.get("text") or "").strip()
                    elif event_type == "intent-end":
                        intent = data.get("intent_output") or {}
                        response_text = _extract_speech(intent)
                        result_data = intent
                    elif event_type == "tts-end":
                        # The URL is nested under tts_output in Assist pipeline events.
                        tts_output = data.get("tts_output") or {}
                        if isinstance(tts_output, dict):
                            tts_url = tts_output.get("url") or tts_url
                        # Keep compatibility with integrations that emit a flat URL.
                        tts_url = data.get("url") or tts_url
                    elif event_type == "run-end":
                        break

                    if handler_id is not None and run_accepted and not audio_sent:
                        chunk_size = 64 * 1024
                        for offset in range(0, len(pcm), chunk_size):
                            await ws.send_bytes(bytes([handler_id]) + pcm[offset:offset + chunk_size])
                        await ws.send_bytes(bytes([handler_id]))
                        audio_sent = True

                if not audio_sent:
                    raise RuntimeError("Assist pipeline did not provide an STT audio handler")
            finally:
                await ws.close()

            audio, mime_type = await _download_tts(session, tts_url)
            speaker_playback = {"requested": False, "played": False}
            if payload.get("play_on_speaker") is True:
                speaker_playback = await _cast_audio_to_speaker(session, audio, mime_type, payload.get("cast_entity_id"))
            return web.json_response({
                "ok": True,
                "transcript": transcript,
                "text": response_text,
                "conversation_id": result_data.get("conversation_id"),
                "pipeline_id": used_pipeline,
                "tts_mime_type": mime_type,
                "tts_audio_base64": base64.b64encode(audio).decode("ascii"),
                "speaker_playback": speaker_playback,
            })
    except (ClientError, TimeoutError, RuntimeError, ValueError) as err:
        _LOGGER.exception("Assist pipeline request failed")
        return web.json_response({"ok": False, "error": str(err)}, status=502)


async def ask(request):
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"}, status=503)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Request body must be valid JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "JSON body must be an object"}, status=400)

    user_text = str(payload.get("text", "")).strip()
    if not user_text:
        return web.json_response({"ok": False, "error": "Missing required field: text"}, status=400)
    if len(user_text) > 4000:
        return web.json_response({"ok": False, "error": "Text exceeds 4000 characters"}, status=413)

    language = str(payload.get("language") or DEFAULT_LANGUAGE).strip()
    agent_id = str(payload.get("agent_id") or DEFAULT_AGENT_ID).strip()
    conversation_id = payload.get("conversation_id")
    if conversation_id is not None:
        conversation_id = str(conversation_id).strip() or None

    conversation_input = {"text": user_text, "language": language}
    if agent_id:
        conversation_input["agent_id"] = agent_id
    if conversation_id:
        conversation_input["conversation_id"] = conversation_id

    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}",
               "Content-Type": "application/json"}
    try:
        async with ClientSession() as session:
            async with session.post(f"{HA_URL}/api/conversation/process",
                                    json=conversation_input, headers=headers,
                                    timeout=90) as response:
                body = await response.json(content_type=None)
                if response.status >= 400:
                    _LOGGER.warning("Home Assistant conversation API returned HTTP %s",
                                    response.status)
                    return web.json_response({
                        "ok": False,
                        "error": "Home Assistant conversation request failed",
                        "status": response.status,
                        "details": body,
                    }, status=502)
    except (ClientError, TimeoutError) as err:
        _LOGGER.exception("Could not reach Home Assistant conversation API")
        return web.json_response({"ok": False, "error": "Could not reach Home Assistant",
                                  "details": str(err)}, status=502)

    result = body.get("response", {}) if isinstance(body, dict) else {}
    speech = result.get("speech", {}) if isinstance(result, dict) else {}
    plain = speech.get("plain", {}) if isinstance(speech, dict) else {}
    speech_text = plain.get("speech", "") if isinstance(plain, dict) else ""
    return web.json_response({
        "ok": True,
        "text": speech_text,
        "conversation_id": body.get("conversation_id") if isinstance(body, dict) else None,
        "agent_id": agent_id or None,
        "raw": body,
    })



async def _media_player_context(session):
    """Build a compact live inventory for Agnes from Home Assistant states."""
    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
    async with session.get(f"{HA_URL}/api/states", headers=headers, timeout=15) as response:
        if response.status != 200:
            raise RuntimeError(f"Could not read Home Assistant media players (HTTP {response.status})")
        states = await response.json(content_type=None)
    players = []
    for item in states:
        if not isinstance(item, dict):
            continue
        entity_id = str(item.get("entity_id", ""))
        if not entity_id.startswith("media_player."):
            continue
        state = str(item.get("state", "unknown"))
        if state in ("unavailable", "unknown"):
            continue
        attrs = item.get("attributes") or {}
        name = str(attrs.get("friendly_name") or entity_id)
        if entity_id == "media_player.nestmini0920":
            name = "Google Nest Mini"
        players.append({"name": name, "entity_id": entity_id, "state": state})
    players.sort(key=lambda item: (item["name"].casefold(), item["entity_id"]))
    return players


def _asks_about_devices(text):
    value = str(text or "").casefold()
    keywords = ("loa", "thiết bị", "thiet bi", "google nest", "google home",
                "nest mini", "media_player", "máy phát", "may phat")
    return any(keyword in value for keyword in keywords)


def _append_device_context(user_text, players):
    lines = [
        "DỮ LIỆU THIẾT BỊ MEDIA PLAYER TRỰC TIẾP TỪ HOME ASSISTANT (dùng dữ liệu này khi trả lời câu hỏi về loa/trình phát; không được nói không tìm thấy thiết bị nếu thiết bị có trong danh sách):"
    ]
    for item in players:
        lines.append(f'- {item["name"]} | entity_id={item["entity_id"]} | state={item["state"]}')
    lines.append("Câu hỏi của người dùng: " + user_text)
    return "\n".join(lines)


async def speak(request):
    """Send an Agnes text turn to a selected Cast player using Home Assistant TTS."""
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"}, status=503)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Request body must be valid JSON"}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "JSON body must be an object"}, status=400)

    user_text = str(payload.get("text", "")).strip()
    if not user_text:
        return web.json_response({"ok": False, "error": "Missing required field: text"}, status=400)
    if len(user_text) > 4000:
        return web.json_response({"ok": False, "error": "Text exceeds 4000 characters"}, status=413)

    player = str(payload.get("cast_entity_id") or CAST_ENTITY_ID).strip()
    tts_entity = str(payload.get("tts_entity_id") or DEFAULT_TTS_ENTITY_ID).strip()
    if not player.startswith("media_player.") or not tts_entity.startswith("tts."):
        return web.json_response({"ok": False, "error": "A valid media_player entity and tts entity are required"}, status=400)

    language = str(payload.get("language") or DEFAULT_LANGUAGE).strip()
    agent_id = str(payload.get("agent_id") or DEFAULT_AGENT_ID).strip()
    conversation_id = payload.get("conversation_id")
    conversation_input = {"text": user_text, "language": language}
    if agent_id:
        conversation_input["agent_id"] = agent_id
    if isinstance(conversation_id, str) and conversation_id.strip():
        conversation_input["conversation_id"] = conversation_id.strip()

    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}", "Content-Type": "application/json"}
    try:
        async with ClientSession() as session:
            device_context_used = False
            if _asks_about_devices(user_text):
                players = await _media_player_context(session)
                conversation_input["text"] = _append_device_context(user_text, players)
                device_context_used = True
            async with session.post(f"{HA_URL}/api/conversation/process", json=conversation_input,
                                    headers=headers, timeout=90) as response:
                body = await response.json(content_type=None)
                if response.status >= 400:
                    return web.json_response({"ok": False, "error": "Agnes conversation request failed",
                                              "status": response.status, "details": body}, status=502)

            result = body.get("response", {}) if isinstance(body, dict) else {}
            speech = result.get("speech", {}) if isinstance(result, dict) else {}
            plain = speech.get("plain", {}) if isinstance(speech, dict) else {}
            reply = str(plain.get("speech", "") if isinstance(plain, dict) else "").strip()
            if not reply:
                return web.json_response({"ok": False, "error": "Agnes returned no speech text",
                                          "conversation": body}, status=502)

            async with session.post(f"{HA_URL}/api/services/tts/speak", headers=headers,
                                    json={"entity_id": tts_entity,
                                          "media_player_entity_id": player,
                                          "message": reply},
                                    timeout=90) as response:
                # Home Assistant service endpoints may return an empty body or a
                # non-JSON response. Do not turn a successful service call into a
                # 502 merely because response.json() cannot decode that body.
                service_text = await response.text()
                if response.status >= 400:
                    try:
                        service_details = __import__("json").loads(service_text) if service_text.strip() else None
                    except ValueError:
                        service_details = service_text[:2000]
                    return web.json_response({"ok": False, "error": "Home Assistant TTS service failed",
                                              "status": response.status, "details": service_details}, status=502)
                service_status = response.status
                service_response_present = bool(service_text.strip())

        return web.json_response({"ok": True, "agent_id": agent_id or None,
                                  "cast_entity_id": player, "tts_entity_id": tts_entity,
                                  "input_text": user_text, "response_text": reply,
                                  "conversation_id": body.get("conversation_id") if isinstance(body, dict) else None,
                                  "tts_service_called": True,
                                  "tts_service_status": service_status,
                                  "tts_service_response_present": service_response_present,
                                  "device_context_used": device_context_used if "device_context_used" in locals() else False,
                                  "playback_confirmed": False})
    except (ClientError, TimeoutError, ValueError) as err:
        _LOGGER.exception("Agnes-to-Cast speech request failed")
        return web.json_response({"ok": False, "error": str(err)}, status=502)


async def preflight(_request):
    """Read-only hardware and container preflight. Never changes routes, ARP or firewall."""
    import json
    import socket
    import subprocess
    import ipaddress

    target_ip = os.environ.get("SPOOFOOGLE_SPEAKER_IP", "").strip()
    target_mac = os.environ.get("SPOOFOOGLE_SPEAKER_MAC", "").strip().lower()
    result = {
        "ok": False,
        "mode": "read-only-preflight",
        "network_changed": False,
        "speaker": {"ip": target_ip or None, "mac_expected": target_mac or None},
        "checks": {},
        "warnings": [],
    }

    try:
        ipaddress.ip_address(target_ip)
    except ValueError:
        result["warnings"].append("Invalid speaker_ip configuration")
        return web.json_response(result, status=400)

    if os.name != "posix":
        result["checks"]["linux"] = False
        result["warnings"].append("Native interception requires Linux")
        return web.json_response(result)

    result["checks"]["linux"] = True
    try:
        status = {}
        with open("/proc/self/status", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("CapEff:"):
                    status["CapEff"] = int(line.split()[1], 16)
                    break
        effective = status.get("CapEff", 0)
        result["checks"]["cap_net_admin"] = bool(effective & (1 << 12))
        result["checks"]["cap_net_raw"] = bool(effective & (1 << 13))
    except (OSError, ValueError, IndexError):
        result["checks"]["cap_net_admin"] = False
        result["checks"]["cap_net_raw"] = False

    def command(args):
        try:
            return subprocess.run(args, capture_output=True, text=True,
                                  timeout=3, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None

    route = command(["ip", "-j", "route", "get", target_ip])
    route_data = []
    if route and route.returncode == 0:
        try:
            route_data = json.loads(route.stdout)
        except ValueError:
            pass
    if route_data:
        result["checks"]["route_to_speaker"] = True
        result["network"] = {
            "interface": route_data[0].get("dev"),
            "source_ip": route_data[0].get("prefsrc") or route_data[0].get("src"),
            "gateway": route_data[0].get("gateway"),
        }
    else:
        result["checks"]["route_to_speaker"] = False
        result["warnings"].append("No route to configured speaker IP")

    nft = command(["nft", "--version"])
    result["checks"]["nftables_available"] = bool(nft and nft.returncode == 0)

    host_listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        host_listener.bind(("0.0.0.0", 443))
        result["checks"]["host_tcp_443_available"] = True
    except OSError:
        result["checks"]["host_tcp_443_available"] = False
        result["warnings"].append("Host TCP port 443 is already in use")
    finally:
        host_listener.close()

    neighbor = command(["ip", "-j", "neigh", "show", "to", target_ip])
    actual_mac = None
    if neighbor and neighbor.returncode == 0:
        try:
            entries = json.loads(neighbor.stdout)
            if entries:
                actual_mac = str(entries[0].get("lladdr", "")).lower() or None
        except ValueError:
            pass
    result["speaker"]["mac_seen"] = actual_mac
    result["checks"]["speaker_mac_matches"] = (
        actual_mac == target_mac if actual_mac and target_mac else None
    )

    ports = {}
    for port in (8008, 8009, 8443, 443, 5555):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1.5)
        try:
            sock.connect((target_ip, port))
            ports[str(port)] = True
        except OSError:
            ports[str(port)] = False
        finally:
            sock.close()
    result["speaker"]["tcp_ports"] = ports

    eureka = {"reachable": False}
    try:
        timeout = __import__("aiohttp").ClientTimeout(total=4)
        async with ClientSession(timeout=timeout) as session:
            async with session.get(f"http://{target_ip}:8008/setup/eureka_info") as response:
                eureka["http_status"] = response.status
                if response.status == 200:
                    data = await response.json(content_type=None)
                    eureka["reachable"] = True
                    eureka["connected"] = data.get("connected")
                    eureka["reported_ip"] = data.get("ip_address")
                    eureka["reported_mac"] = str(data.get("mac_address", "")).lower()
                    eureka["cast_build_revision"] = data.get("cast_build_revision")
                    result["checks"]["eureka_mac_matches"] = (
                        eureka["reported_mac"] == target_mac if target_mac else None
                    )
    except (ClientError, TimeoutError, ValueError):
        pass
    result["speaker"]["eureka"] = eureka

    required = (
        result["checks"].get("linux") is True
        and result["checks"].get("cap_net_admin") is True
        and result["checks"].get("cap_net_raw") is True
        and result["checks"].get("route_to_speaker") is True
        and result["checks"].get("nftables_available") is True
        and result["checks"].get("host_tcp_443_available") is True
        and eureka.get("reachable") is True
        and eureka.get("reported_mac") == target_mac
    )
    result["ok"] = bool(required)
    if not result["checks"].get("cap_net_admin"):
        result["warnings"].append("Container lacks CAP_NET_ADMIN")
    if not result["checks"].get("cap_net_raw"):
        result["warnings"].append("Container lacks CAP_NET_RAW")
    if result["checks"].get("speaker_mac_matches") is False:
        result["warnings"].append("Neighbor MAC differs from configured speaker MAC")
    if eureka.get("reported_mac") and eureka.get("reported_mac") != target_mac:
        result["warnings"].append("Eureka MAC differs from configured speaker MAC")
    result["warnings"].append(
        "Preflight does not validate TLS interception, microphone capture or native S3 playback."
    )
    return web.json_response(result)



async def native_status(_request):
    path = Path("/data/spoofoogle/native_status.json")
    if not path.is_file():
        return web.json_response({"ok": True, "state": "not_started", "network_changed": False})
    try:
        value = __import__("json").loads(path.read_text(encoding="utf-8"))
        return web.json_response({"ok": value.get("state") in ("active", "disabled", "stopped"), "native": value})
    except (OSError, ValueError):
        return web.json_response({"ok": False, "error": "Native status file is unreadable"}, status=500)

async def native_diagnostics(_request):
    """Return bounded, read-only TLS evidence; never starts the native runtime."""
    from tls_diagnostics import build_diagnostics
    return web.json_response(build_diagnostics())


async def native_cert_files(_request):
    """List certificate filenames and metadata only; never reads certificate/key contents."""
    from tls_diagnostics import certificate_inventory
    return web.json_response(certificate_inventory())


def main():
    if not API_KEY:
        raise RuntimeError("Set the add-on API Key in Configuration before starting.")
    app = web.Application(client_max_size=20 * 1024 * 1024, middlewares=[api_auth])
    app.router.add_get("/health", health)
    app.router.add_get("/voice", voice_page)
    app.router.add_get("/api/audio/{token}", cached_audio)
    app.router.add_get("/api/preflight", preflight)
    app.router.add_get("/api/native/status", native_status)
    app.router.add_get("/api/native/diagnostics", native_diagnostics)
    app.router.add_get("/api/native/cert-files", native_cert_files)
    app.router.add_get("/api/pipelines", pipelines)
    app.router.add_get("/api/media_players", media_players)
    app.router.add_post("/api/player/control", player_control)
    app.router.add_post("/api/device-alias", set_nestmini_alias)
    app.router.add_post("/api/assist", assist)
    app.router.add_post("/api/ask", ask)
    app.router.add_post("/api/speak", speak)
    web.run_app(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
