# Native runtime port plan

Status: the preview branch now packages the pinned native Spoofoogle runtime, patches the synchronous voice engine to use Home Assistant Assist, and supervises the native listener plus upstream network forwarder. It is still an experimental candidate and has not passed a physical speaker voice-turn test.

## Pinned upstream source

- Repository: https://github.com/bskrobek/spoofoogle
- Audited upstream commit: c0cb7cd9e4dd30c0d603f5bd70b8e6f1a0d364e1
- Upstream release line: 0.8.0-alpha.6
- The Docker build fetches this exact commit, not a floating branch.

## Implemented in this preview

1. ha_assist_native.py converts captured float PCM to mono PCM16, submits it to the selected HA Assist pipeline through the authenticated WebSocket API, retrieves the authenticated TTS proxy audio, and uses FFmpeg to normalize it to 24 kHz mono WAV.
2. patch_native_engine.py strictly patches the pinned native_engine.py so HA Assist owns STT, conversation and TTS. It skips local Whisper/Piper inference in HA mode, disables the local timer probe to avoid executing an action twice, and skips Whisper-only stop diagnostics.
3. The same patch adjusts offline_bot.py egress policy to allow the resolved Supervisor endpoint and disables external model-provider egress in HA mode.
4. native_runtime.py creates the single-speaker network profile, verifies the configured speaker/router MACs, checks TCP 8009 and host TCP 443, starts the native TLS/S3 listener first, then starts the upstream scoped nftables/ARP forwarder.
5. Shutdown stops the forwarder before the listener, allowing upstream cleanup to restore the router ARP entry; it also removes only the upstream-owned nftables table.
6. entrypoint.py keeps the management API alive if native preflight fails, and exposes native status through /api/native/status.

## Required Home Assistant speech configuration

- Assist STT: existing Google Cloud STT, vi-VN.
- Conversation agent: conversation.agnes_2_5_pro_alpha_ai_agent.
- Assist pipeline: 01krjw3070dz7fhn1dcabwyg85.
- TTS: existing tts.wyoming_vietnamese_2, voice Mai Chi.

The native adapter selects the configured pipeline. The selected pipeline itself must contain the expected Google Cloud STT, Agnes agent and Wyoming TTS configuration.

## Network and safety constraints

- Existing Spoofoogle Bridge 0.3.1 and port 8100 remain untouched.
- Unified management API uses port 8101.
- Native listener requires host TCP port 443 to be free.
- Native interception is disabled by default and requires two separate options to be enabled.
- The upstream forwarder redirects the configured speaker IPv4 HTTP/HTTPS traffic and blocks forwarded IPv4 WAN traffic while active.
- The pinned upstream forwarder does not isolate IPv6. Do not claim complete WAN isolation.
- No firmware update, factory reset, host firewall flush, or unrelated nftables table modification is performed.
- Keep the upstream source commit pinned and rebuild when the audited commit or patch anchors change.

## Remaining release gates

- GitHub Actions image build and Python tests must pass on the pinned source.
- Confirm that the target HAOS host can bind port 443 and that the required Linux capabilities are present.
- Hardware test on this exact Google Home Mini: original wake word, microphone capture, audible native S3 reply on the same speaker, and one follow-up turn.
- Failure/restart tests must confirm ARP restoration, scoped nftables cleanup, and continued HA access.
- Verify that the selected Assist pipeline actually uses Google Cloud STT vi-VN, Agnes and Wyoming Mai Chi.

Until the hardware and recovery tests pass, this is an experimental install candidate, not a verified production replacement for Google Assistant.
