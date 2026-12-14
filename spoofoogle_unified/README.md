# Spoofoogle Unified 0.1.0

This is a **safe integration preview**, not yet the complete native Google Home Mini transport.

Included:
- The tested Spoofoogle HA Bridge Assist API, exposed on port 8101.
- Existing HA Assist pipeline and Agnes Agent defaults.
- Speaker identity settings for the single intended Google Home Mini.
- Native/Cast output mode setting reserved for the transport integration.
- Network capabilities requested for later preflight.

Safety:
- `enable_interception` defaults to `false`.
- This preview does not install nftables rules, alter ARP, redirect traffic, or suppress Google Assistant traffic.
- Do not enable interception until the original Spoofoogle native transport has been ported and the target device has been verified on the live LAN.
- Existing `spoofoogle_ha` 0.3.1 remains untouched as rollback.

The next integration stage is porting the upstream native gRPC/S3 transport and replacing its local STT/TTS path with this add-on's HA Assist endpoint. Native wake-word and playback cannot be claimed functional in this preview.
