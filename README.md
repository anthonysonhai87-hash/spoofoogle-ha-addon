# Spoofoogle HA Add-on

A secured bridge between the Spoofoogle speaker transport and the Home Assistant Assist Pipeline.

## Version 0.3.0

This release adds an audio-to-audio Assist Pipeline endpoint. The pipeline selected in Home Assistant supplies the STT engine, conversation agent and TTS engine. Configure that pipeline to use:

- Speech-to-text: Google Cloud Speech-to-Text (Vietnamese, `vi-VN`).
- Conversation agent: Agnes, `conversation.agnes_2_5_pro_alpha_ai_agent`.
- Text-to-speech: Wyoming ZeroTTS, voice Mai Chi.

The add-on does not need a separate Google Cloud key when the Google Cloud STT integration is already configured in Home Assistant.

## Important scope

This add-on is an Assist Pipeline bridge, not the complete Spoofoogle speaker transport. It accepts PCM audio from a caller and returns the transcript, Agnes response and synthesized audio. It does not itself discover/intercept Google Home Mini Gen 1, capture its microphone stream, or send audio over Spoofoogle's native S3 speaker protocol. The upstream Linux transport still needs an adapter to call this API.

## Install / update

Repository: `https://github.com/anthonysonhai87-hash/spoofoogle-ha-addon`

In Home Assistant, refresh the add-on repository and update to **0.3.0**.

## Configure Home Assistant first

Create or edit an Assist pipeline under **Settings → Voice assistants** (wording may vary by HA version):

1. Select Google Cloud Speech-to-Text as the STT engine and Vietnamese (`vi-VN`).
2. Select the Agnes conversation agent. Its entity ID must be `conversation.agnes_2_5_pro_alpha_ai_agent`.
3. Select the Wyoming ZeroTTS TTS engine and the **Mai Chi** voice.
4. Save the pipeline and make it the preferred pipeline, or set its ID in the add-on's `pipeline_id` option.

The add-on's `/api/pipelines` endpoint lists available pipeline IDs and names. It is protected by `X-API-Key`.

## Add-on configuration

- `api_key`: set a long random secret. Requests without it are rejected.
- `agent_id`: retained for the legacy text endpoint `/api/ask`. The Assist Pipeline uses the conversation agent configured in the selected HA pipeline.
- `pipeline_id`: optional Assist pipeline ID. Leave blank to use HA's preferred pipeline.
- `language`: default language for the legacy text endpoint.
- `log_level`: `info`.

The API listens on port `8100`. Do not expose this port to the public Internet.

## API

### Health

```http
GET /health
```

### List Assist pipelines

```http
GET /api/pipelines
X-API-Key: YOUR_SECRET
```

### Audio Assist request

`POST /api/assist` accepts **raw mono 16-bit signed little-endian PCM**, Base64 encoded. The sample rate must be 16000, 24000 or 48000 Hz. Audio must not include a WAV header.

Example request body:

```json
{
  "audio_base64": "BASE64_OF_RAW_PCM_S16LE_MONO",
  "sample_rate": 16000,
  "timeout": 120
}
```

Optional fields: `pipeline_id`, `conversation_id`, `device_id`.

The response includes:
- `transcript`: Google Cloud STT result from the selected pipeline.
- `text`: spoken response returned by the configured conversation agent.
- `conversation_id`: conversation continuity identifier, when supplied by HA.
- `tts_mime_type`: audio content type.
- `tts_audio_base64`: synthesized audio from the pipeline's configured Wyoming TTS.

PowerShell example for testing a prepared raw PCM file:

```powershell
$bytes = [System.IO.File]::ReadAllBytes("C:\temp\question.pcm")
$body = @{
  audio_base64 = [Convert]::ToBase64String($bytes)
  sample_rate = 16000
  timeout = 120
} | ConvertTo-Json -Compress
$headers = @{ "X-API-Key" = "YOUR_SECRET" }
Invoke-RestMethod -Uri "http://192.168.1.21:8100/api/assist" -Method POST -Headers $headers -ContentType "application/json" -Body $body
```

### Legacy text request

`POST /api/ask` remains available for text-only testing.

## Security

Use a long random API key. The API is intended for your private LAN only; do not forward port 8100 to the Internet. Rotate any key that has been pasted into a chat or shared command.
