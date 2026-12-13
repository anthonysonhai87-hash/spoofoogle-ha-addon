import hmac
import logging
import os
from aiohttp import web, ClientSession, ClientError

HOST = "0.0.0.0"
PORT = 8100
HA_URL = "http://supervisor/core"
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
API_KEY = os.environ.get("ADDON_API_KEY", "")
DEFAULT_AGENT_ID = os.environ.get("ADDON_AGENT_ID", "").strip()
DEFAULT_LANGUAGE = os.environ.get("ADDON_LANGUAGE", "vi").strip() or "vi"
LOG_LEVEL = os.environ.get("ADDON_LOG_LEVEL", "info").upper()

logging.basicConfig(level=getattr(logging, LOG_LEVEL, logging.INFO),
                    format="%(asctime)s %(levelname)s %(message)s")
_LOGGER = logging.getLogger("spoofoogle_ha")


@web.middleware
async def api_auth(request, handler):
    if request.path == "/health":
        return await handler(request)
    supplied = request.headers.get("X-API-Key", "")
    if not API_KEY or not hmac.compare_digest(supplied, API_KEY):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    return await handler(request)


async def health(_request):
    ha_connected = False
    ha_status = None
    if SUPERVISOR_TOKEN:
        headers = {"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
        try:
            async with ClientSession() as session:
                async with session.get(f"{HA_URL}/api/", headers=headers,
                                       timeout=5) as response:
                    ha_status = response.status
                    ha_connected = response.status == 200
        except (ClientError, TimeoutError):
            _LOGGER.warning("Health check could not reach Home Assistant API")
    return web.json_response({
        "ok": ha_connected and bool(DEFAULT_AGENT_ID),
        "service": "spoofoogle-ha-bridge",
        "mode": "text-prototype",
        "ha_connected": ha_connected,
        "ha_status": ha_status,
        "agent_configured": bool(DEFAULT_AGENT_ID),
        "agent_id": DEFAULT_AGENT_ID or None,
    })


async def ask(request):
    if not SUPERVISOR_TOKEN:
        return web.json_response({"ok": False, "error": "Supervisor token is unavailable"},
                                 status=503)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Request body must be valid JSON"},
                                 status=400)
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": "JSON body must be an object"},
                                 status=400)

    user_text = str(payload.get("text", "")).strip()
    if not user_text:
        return web.json_response({"ok": False, "error": "Missing required field: text"},
                                 status=400)
    if len(user_text) > 4000:
        return web.json_response({"ok": False, "error": "Text exceeds 4000 characters"},
                                 status=413)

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


def main():
    if not API_KEY:
        raise RuntimeError("Set the add-on API Key in Configuration before starting.")
    app = web.Application(client_max_size=64 * 1024, middlewares=[api_auth])
    app.router.add_get("/health", health)
    app.router.add_post("/api/ask", ask)
    web.run_app(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
