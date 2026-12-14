# Spoofoogle Home Assistant Add-ons

This repository contains two separate add-ons. Keep the existing Bridge installed when trying Unified so you have a rollback path.

## Add-ons

### Spoofoogle HA Bridge 0.3.1
- Existing Assist audio bridge on port 8100.
- Accepts PCM audio from a caller and returns transcript, response text and HA TTS audio.
- Does not capture the Google Home Mini microphone or play through native S3.
- Keep this installed as the fallback while testing Unified.

### Spoofoogle Unified 0.2.1
- New experimental candidate for Google Home Mini Gen 1 native voice transport.
- Packages upstream Spoofoogle at pinned commit `c0cb7cd9e4dd30c0d603f5bd70b8e6f1a0d364e1`.
- Routes captured audio through the configured Home Assistant Assist pipeline and sends the returned audio through the upstream native S3 path to the same speaker.
- No Cast playback fallback in the native voice path.
- Management API on port 8101.
- Native interception is OFF by default and requires two separate options to be enabled.

**Hardware validation is still required.** CI verifies Python code, the upstream integration patch and the Docker image build. It cannot verify wake-word capture, native microphone transport or audible S3 playback on your physical Mini. Do not treat Unified as a verified Google Assistant replacement until a real voice turn, follow-up turn and network recovery test pass.

## Install

Add this repository in Home Assistant under **Settings → Add-ons → Add-on Store → Repositories**:

`https://github.com/anthonysonhai87-hash/spoofoogle-ha-addon`

After refreshing the repository, the two add-ons appear separately. Install **Spoofoogle Unified** only when its version is available on the repository's default branch. Do not uninstall Bridge 0.3.1 during the trial.

## Home Assistant Assist pipeline

Configure the selected Assist pipeline with:
- STT: existing Google Cloud Speech-to-Text, Vietnamese (`vi-VN`).
- Conversation agent: Agnes, `conversation.agnes_2_5_pro_alpha_ai_agent`.
- TTS: existing Wyoming engine `tts.wyoming_vietnamese_2`, voice **Mai Chi**.

Unified's configured pipeline ID is `01krjw3070dz7fhn1dcabwyg85`. The pipeline itself must contain the above STT, conversation and TTS selections.

## Unified first-start settings

- Set a strong `api_key`.
- Speaker IP: `192.168.1.13`.
- Speaker MAC: `BC:DF:58:07:D9:A4`.
- Leave `enable_native_interception` and `confirm_native_interception` both **false** on first start.
- Use the authenticated `GET /api/preflight` and `GET /api/native/status` endpoints before considering native mode.

Native interception requires host TCP port 443 and Linux network capabilities. The upstream forwarder redirects the configured speaker's IPv4 HTTP/HTTPS traffic and blocks its forwarded IPv4 WAN traffic while active; it does not isolate IPv6. This may affect Google Home cloud features. Keep the existing Bridge as rollback and do not enable interception until the read-only preflight is clean and the test plan is understood.

## Legacy Bridge API

Bridge 0.3.1 listens on port 8100. Unified's management API listens on port 8101. Both use an API key in the `X-API-Key` header. Do not expose either port directly to the public Internet.


### Native TLS files for Unified

Native interception requires the existing matching TLS certificate chain and private key from the original Spoofoogle installation. They are not included in the repository. Place `leaf_chain_new3.pem` and `leaf_googleapis.key.pem` under `/share/spoofoogle/certs/`. Unified mounts the share read-only and validates the pair before changing speaker traffic. Never upload the private key to GitHub.
