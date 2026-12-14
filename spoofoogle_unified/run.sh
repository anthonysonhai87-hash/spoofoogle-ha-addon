#!/usr/bin/with-contenv bashio
set -e
export ADDON_API_KEY="$(bashio::config 'api_key')"
export ADDON_AGENT_ID="$(bashio::config 'agent_id')"
export ADDON_PIPELINE_ID="$(bashio::config 'pipeline_id')"
export ADDON_LANGUAGE="$(bashio::config 'language')"
export ADDON_LOG_LEVEL="$(bashio::config 'log_level')"
export SPOOFOOGLE_SPEAKER_IP="$(bashio::config 'speaker_ip')"
export SPOOFOOGLE_SPEAKER_MAC="$(bashio::config 'speaker_mac')"
exec python3 /app/server.py
