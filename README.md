# Spoofoogle HA Add-on (prototype)

This repository contains an early text-only bridge prototype for Home Assistant.

## Important status
This is **not yet a complete Spoofoogle integration**. It does not capture Google Home Mini microphone audio, implement the speaker's native audio transport, or play TTS audio through the Mini. It does not yet connect Wyoming STT/TTS audio streams or automatically resolve the Assist pipeline ID for the user's `aneg agent`.

## Planned architecture
- Google Home Mini Gen 1: native wake word and speaker hardware.
- Spoofoogle bridge: device transport and audio session integration (not implemented yet).
- Home Assistant Assist: conversation handling.
- Existing Home Assistant Wyoming services: Vietnamese STT and TTS.

## Prototype API
- `GET /health`
- `POST /api/ask`

The API forwards text to Home Assistant's local `/api/conversation/process` endpoint using the Supervisor token and returns the spoken response text.

## Install repository
Add this repository URL to Home Assistant Add-on Store:
`https://github.com/anthonysonhai87-hash/spoofoogle-ha-addon`

Do not rely on it as a working hands-free Google Home Mini bridge until audio transport and end-to-end tests are implemented.
