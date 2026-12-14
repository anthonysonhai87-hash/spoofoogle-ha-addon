# Spoofoogle Unified 0.1.1

This release adds a **read-only hardware/container preflight** to the isolated HAOS add-on.

Included:
- Existing tested Home Assistant Assist bridge API on port 8101.
- Agnes conversation agent and configured Assist pipeline defaults.
- Single-speaker identity pinned to Google Home Mini Gen 1 at `192.168.1.13`.
- `GET /api/preflight` checks Linux runtime, effective `CAP_NET_ADMIN`/`CAP_NET_RAW`, route, nftables availability, neighbor MAC, Cast TCP ports and the read-only Eureka endpoint.
- Existing `spoofoogle_ha` 0.3.1 remains untouched.

Safety:
- Preflight is read-only. It does not change ARP, routes, nftables, DNS, firewall or speaker settings.
- No Cast output path is offered.
- Native microphone interception and native S3 playback are **not yet integrated**. A successful preflight is not proof that the microphone or native audio channel works.
- No firmware update, factory reset or Internet blocking is performed.

Call `GET http://HA_IP:8101/api/preflight` with the configured `X-API-Key` header. Keep the existing Bridge 0.3.1 installed as rollback. This release is a diagnostic step, not a working replacement for Google Assistant.
