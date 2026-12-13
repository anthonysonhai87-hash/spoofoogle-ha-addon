# Spoofoogle HA Add-on (prototype)

A small Home Assistant add-on that exposes a **secured text HTTP bridge** to Home Assistant's conversation API.

## Current status: text bridge only

This is **not a complete Spoofoogle port** and is not yet a hands-free Google Home Mini integration.

Implemented in v0.2.4:
- Home Assistant add-on packaging.
- `GET /health` health endpoint.
- `POST /api/ask` text endpoint routed to Home Assistant `/api/conversation/process`.
- API-key authentication using the `X-API-Key` request header.
- Optional configured conversation `agent_id`.
- Conversation ID passthrough for follow-up turns.
- Vietnamese is the default request language.

Not implemented:
- Google Home Mini Gen 1 discovery, wake-word session interception or microphone audio capture.
- Spoofoogle's native speaker audio transport and reply protocol.
- Streaming STT/TTS audio.
- Direct Wyoming audio transport.
- Automatic discovery of the Home Assistant conversation agent ID.

The add-on does not use a separate OpenAI/Gemini key. Home Assistant's own configured conversation agent processes the text request.

## Add repository to Home Assistant

1. Open **Settings → Add-ons → Add-on Store**.
2. Open the menu (⋮) → **Repositories**.
3. Add `https://github.com/anthonysonhai87-hash/spoofoogle-ha-addon`.
4. Refresh the store and install **Spoofoogle HA Bridge (prototype)**.

## Configure before starting

In the add-on **Configuration** tab:
- `api_key`: set a long random secret. Requests without it are rejected.
- `agent_id`: defaults to `conversation.agnes_2_5_pro_alpha_ai_agent`; change it only if you want another Home Assistant conversation agent.
- `language`: `vi`.
- `log_level`: `info`.

Save and start the add-on. The API listens on port `8100`. Do not expose this port to the public Internet.

## Test

Health check (does not require the API key):

```bash
curl http://HOME_ASSISTANT_LAN_IP:8100/health
```

Text request:

```bash
curl -X POST http://HOME_ASSISTANT_LAN_IP:8099/api/ask \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_CONFIGURED_SECRET" \
  -d '{"text":"Bật đèn phòng khách","language":"vi"}'
```

Optional request fields:
- `agent_id`: override the configured agent for this turn.
- `conversation_id`: continue an existing Home Assistant conversation.

The configured `agent_id` must be the actual Home Assistant conversation agent ID, not merely its display name. The display label `aneg agent` is not enough to infer that ID.

## Planned next engineering stages

1. Confirm the actual HA conversation agent ID and test the text bridge against the user's Assist agent.
2. Add Assist pipeline audio input/output using supported Home Assistant interfaces.
3. Integrate the upstream Spoofoogle Gen 1 speaker transport.
4. Route Vietnamese STT/TTS through the existing Home Assistant Wyoming pipeline and validate a full spoken round trip.

Spoofoogle upstream has host-level Linux, networking and device-protocol requirements. Simply wrapping its source in an add-on does not make those requirements work inside HAOS. The speaker transport must be ported and tested rather than assumed.
