# Spoofoogle Unified 0.2.1 · Hybrid voice client

A single Home Assistant add-on that packages the pinned Spoofoogle native voice transport and routes captured speech through the existing Home Assistant Assist pipeline.

## Hybrid voice client (first delivery)

Open `https://<your-ha-host>/voice` through an HTTPS reverse proxy or Cloudflare Tunnel. Enter the add-on API key, allow microphone access, speak, then press **Dừng và gửi**. The browser sends mono PCM16 audio to `/api/assist`; Home Assistant runs the configured Assist pipeline and returns transcript, Agnes response and TTS audio. The response is played by the browser device. The API key is held only in page memory and is not stored in local storage. Microphone access requires a secure browser context (HTTPS or localhost).

This is the safe hybrid milestone: it validates the complete microphone → HA Assist → Agnes → Wyoming TTS round trip without Cast or native network interception. It does **not** yet send audio to the Google Mini speaker.

## Native voice path

1. Google Home Mini Gen 1 keeps its original firmware and local wake-word behavior.
2. The pinned Spoofoogle native S3 listener receives the speaker voice request.
3. Captured audio is submitted to the configured Home Assistant Assist pipeline.
4. The pipeline is expected to use Google Cloud STT (vi-VN), the Agnes conversation agent, and Wyoming TTS voice Mai Chi.
5. The returned TTS audio is normalized to 24 kHz mono WAV and encoded by the upstream native S3 sender back to the same Mini.

There is no Cast playback fallback in the native voice path.

## Install configuration

- Set a strong api_key.
- Keep the existing pipeline ID: 01krjw3070dz7fhn1dcabwyg85.
- Keep the Agnes agent ID: conversation.agnes_2_5_pro_alpha_ai_agent.
- Speaker IP/MAC defaults target the already identified Mini: 192.168.1.13 / BC:DF:58:07:D9:A4.
- Native interception is off by default. Both enable_native_interception and confirm_native_interception must be enabled before the runtime is started. If either is off, only the Hybrid Assist API runs.
- Check GET /api/preflight and GET /api/native/status using the API key before enabling interception.

## Important network warning

Native interception uses the upstream scoped nftables rules and ARP forwarder. It redirects the configured speaker IPv4 HTTP/HTTPS voice traffic and blocks its forwarded IPv4 WAN traffic while active. The upstream forwarder does not isolate IPv6. This is experimental and may affect Google Home cloud functions while enabled. The add-on does not modify firmware, reset the speaker, flush the host firewall, or change unrelated nftables tables.

Port 443 on the HAOS host must be free. If it is occupied, native mode refuses to start. On shutdown the forwarder is asked to restore the router ARP mapping and its own nftables table is removed. Keep the existing Spoofoogle Bridge 0.3.1 installed as rollback.

## Validation boundary

The image packages the pinned upstream runtime, the HA Assist STT/conversation/TTS adapter, and a supervised native listener/network-forwarder lifecycle. CI checks the adapter, patch anchors and image build. A successful image build or read-only preflight does not prove that this physical speaker completes wake-word capture and native S3 playback. The hardware release gate remains a real voice turn and a follow-up turn on the target Mini. Do not treat this experimental build as a verified production replacement until those tests pass.


## Native TLS certificate bundle (required for interception)

The pinned upstream listener requires an owner-provisioned certificate chain and matching private key. These files are intentionally not committed to GitHub or embedded in the Docker image.

Native mode cannot start without the matching owner-provisioned files `leaf_chain_new3.pem` and `leaf_googleapis.key.pem` in `/share/spoofoogle/certs/`. These files are not included in the repository or image. If the matching original pair is unavailable, leave both native switches off. Do not create placeholder files, generate a random key, or enable network interception without a validated matching pair.


## Hybrid operation

For the hybrid client, keep `enable_native_interception: false` and `confirm_native_interception: false`. The API and `/voice` client run independently of native TLS certificates. Do not create placeholder certificate files. Native mode remains experimental and separate from the hybrid path.

## Optional Google Home Mini Cast output (0.2.4)

This is optional speaker output for the Hybrid Assist flow. It does not replace the Mini's native microphone, Hey Google wake word, or native S3 playback. The browser remains the microphone; HA Assist/Agnes generates TTS; when the user checks the Cast option, the add-on asks Home Assistant to play a short-lived audio URL on the configured Cast media_player entity.

Configuration:
- On `/voice`, enter the API key and tap **Tải danh sách loa Home Assistant**. Choose the Google Home Mini from the discovered `media_player` entities. Alternatively set `cast_entity_id` in add-on Configuration.
- `cast_media_base_url`: an HTTP(S) URL reachable by the speaker on the home LAN. Default: `http://192.168.1.21:8101`.
- Audio is kept in memory only, served through a random one-time token, and expires after 3 minutes.
- Leave the Cast checkbox off to keep playback on the iPhone/browser.
- This is optional Cast output, not native wake-word capture. Keep both native interception switches off.