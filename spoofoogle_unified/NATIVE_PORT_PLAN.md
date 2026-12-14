# Native runtime port plan

Status: engineering plan only. This file does not claim that native microphone capture or native S3 playback is implemented in this add-on.

## Pinned upstream source

- Repository: https://github.com/bskrobek/spoofoogle
- Audited upstream commit: c0cb7cd9e4dd30c0d603f5bd70b8e6f1a0d364e1
- Upstream release line: 0.8.0-alpha.6
- License: MIT (third-party assets, models and Python dependencies retain their own licenses).

Do not build from an unpinned `main` branch. A release build must vendor or fetch this exact commit and verify its archive digest.

## Required runtime components

The native path is not a single Python HTTP handler. The upstream implementation includes:

1. `offline_bot.py`: TLS/h2 listener for the speaker's native voice/S3 connection.
2. `device_test_worker.py` and `device_manager.py`: per-speaker worker lifecycle, identity checks and recovery.
3. `linux_network.py` and `probe_forwarder.py`: scoped nftables/ARP forwarding and LAN handling.
4. `native_engine.py`, `s3_offline.py`, `native_s3_speaker.py`: captured FLAC decoding, request processing and native Opus/S3 response frames.
5. `device_onboarding.py`, bootstrap/OAuth capture, TLS profiles and the panel: speaker preparation and diagnostics.

The upstream installer generates systemd units for the panel, manager, voice and network services. Home Assistant add-ons do not provide systemd inside the container. The add-on therefore needs a supervised process model with explicit startup ordering, readiness checks, signal forwarding, bounded restart policy and coordinated shutdown. It must not emulate systemd by running a privileged nested init.

## Home Assistant speech adapter target

The required user configuration is:

- Assist STT: existing Google Cloud STT, `vi-VN`.
- Conversation agent: `conversation.agnes_2_5_pro_alpha_ai_agent`.
- Assist pipeline: `01krjw3070dz7fhn1dcabwyg85`.
- TTS: existing `tts.wyoming_vietnamese_2`, voice `Mai Chi`.

The native engine currently initializes local Faster-Whisper and its speech pipeline initializes local Piper. A real HA adapter must replace both stages as a single transaction:

1. Preserve captured speaker audio and submit it to the selected HA Assist pipeline using the Supervisor token and the Assist pipeline WebSocket protocol.
2. Require a completed STT/intent/TTS event sequence; reject missing handlers, incomplete runs and unexpected TTS URLs.
3. Retrieve the HA TTS audio through the authenticated Supervisor API.
4. Decode/resample the returned audio to the exact format accepted by the native S3 encoder.
5. Submit the response through the native S3 voice connection. Never route voice replies through Cast.
6. Keep conversation IDs per speaker and prevent retries after a request may already have executed.

The adapter must not silently fall back to local Whisper/Piper or Cast. If Assist fails, return a bounded native error response and preserve a diagnostic reason without logging credentials or audio.

## Add-on process and network constraints

- Keep the existing Bridge 0.3.1 add-on and port 8100 untouched.
- Keep Unified's management/API port separate from the native speaker listener.
- Verify whether host port 443 can be bound on the target HAOS installation before enabling the native listener. A port conflict is a hard preflight failure, not a reason to switch to Cast.
- Require the exact speaker IP/MAC and a route on the same permitted LAN.
- Do not install nftables rules, alter ARP, block WAN, or change DNS during installation or read-only preflight.
- Network interception must be an explicit, reversible runtime state with a dedicated cleanup path on SIGTERM, crash, watchdog restart and add-on stop.
- Use only narrowly scoped rules for the configured speaker. Never flush the host firewall or replace unrelated nftables tables.
- The add-on must not run a general-purpose root shell or accept arbitrary commands from its API.
- Persistent configuration, OAuth/device material and model/cache data must live under the add-on data directory with restrictive permissions.

## Release gates

A candidate is not installable as a full replacement until all of these are true:

- Image builds reproducibly for the supported HAOS architecture.
- All Python and native-library dependencies install in the image; startup does not run pip or download code.
- Process supervisor starts, monitors and shuts down all required services without systemd.
- Read-only preflight confirms Linux capabilities, route, interface, speaker identity, required ports and host listener availability.
- Synthetic protocol tests pass for capture framing, FLAC extraction, Assist submission, TTS retrieval, Opus encoding and native S3 frame sequencing.
- Hardware test confirms original wake word, microphone capture, an audible native reply on the same speaker, and a follow-up turn.
- Failure/restart tests confirm interception cleanup and that Google Home pairing/firmware are not changed.
- HA speech test confirms Google Cloud STT `vi-VN`, the Agnes agent and Wyoming Mai Chi voice are actually selected.
- Documentation clearly states firmware support and the known TLS compatibility caveat.

Until every gate passes, keep the add-on marked experimental and do not describe it as a complete Google Assistant replacement.
