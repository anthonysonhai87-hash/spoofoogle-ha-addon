import logging
import os
from aiohttp import web, ClientSession, ClientError

HOST = "0.0.0.0"
PORT = 8099
HA_URL = "http://supervisor/core"
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
DEFAULT_AGENT_ID = os.environ.get("ADDON_AGENT_ID", "").strip()
DEFAULT_LANGUAGE = os.environ.get("ADDON_LANGUAGE", "vi").strip() or "vi"
LOG_LEVEL = os.environ.get("ADDON_LOG_LEVEL", "info").upper()

logging.basicConfig(level=getattr(logging, LOG_LEVEL, logging.INFO),
                    format="%(asctime)s %(levelname)s %(message)s")
_LOGGER = logging.getLogger("spoofoogle_ha")


async def health(_request):
    return web.json_response({"ok": True, "service": "spoofoogle-ha-bridge",
                              "mode": "text-prototype"})


async def ask(request):
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "SUPERVISOR_TOKEN is not available"},
                                 status=503)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Request body must be valid JSON"},
                                 status=400)

    text = str(payload.get("text", "")).strip()
    if not text:
        return web.json_response({"ok": False, "error": "Missing required field: text"},
                                 status=400)

    language = str(payload.get("language") or DEFAULT_LANGUAGE)
    agent_id = str(payload.get("agent_id") or DEFAULT_AGENT_ID).strip()
    conversation_input = {"text": text, "language": language}
    if agent_id:
        conversation_input["agent_id"] = agent_id

    headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}",
               "Content-Type": "application/json"}
    try:
        async with ClientSession() as session:
            async with session.post(f"{HA_URL}/api/conversation/process",
                                    json=conversation_input, headers=headers,
                                    timeout=90) as response:
                body = await response.json(content_type=None)
                if response.status >= 400:
                    _LOGGER.warning("Home Assistant returned HTTP %s", response.status)
                    return web.json_response({"ok": False,
                        "error": "Home Assistant conversation request failed",
                        "status": response.status, "details": body}, status=502)
    except (ClientError, TimeoutError) as err:
        _LOGGER.exception("Could not reach Home Assistant conversation API")
        return web.json_response({"ok": False, "error": "Could not reach Home Assistant",
                                  "details": str(err)}, status=502)

    result = body.get("response", {}) if isinstance(body, dict) else {}
    speech = result.get("speech", {}) if isinstance(result, dict) else {}
    plain = speech.get("plain", {}) if isinstance(speech, dict) else {}
    speech_text = plain.get("speech", "") if isinstance(plain, dict) else ""
    return web.json_response({"ok": True, "text": speech_text,
        "conversation_id": body.get("conversation_id") if isinstance(body, dict) else None,
        "raw": body})


def main():
    app = web.Application(client_max_size=1024 * 1024)
    app.router.add_get("/health", health)
    app.router.add_post("/api/ask", ask)
    web.run_app(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
