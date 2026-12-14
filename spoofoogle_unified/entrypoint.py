"""HA add-on entrypoint. Keeps the management API alive on native preflight errors."""
import json, os, shutil, signal, subprocess, sys, time
from pathlib import Path

OPTIONS = Path("/data/options.json")
SOURCE_APP = Path("/opt/spoofoogle/app")
DATA_APP = Path("/data/spoofoogle/app")
STOP = False
CHILDREN = []

def stop_handler(_sig, _frame):
    global STOP
    STOP = True

def main():
    global STOP
    options = json.loads(OPTIONS.read_text(encoding="utf-8"))
    api_key = str(options.get("api_key", "")).strip()
    if not api_key:
        raise RuntimeError("Set api_key in the add-on Configuration before starting.")
    DATA_APP.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SOURCE_APP, DATA_APP, dirs_exist_ok=True)
    env = os.environ.copy()
    env.update({
        "ADDON_API_KEY": api_key,
        "ADDON_AGENT_ID": str(options.get("agent_id", "")),
        "ADDON_PIPELINE_ID": str(options.get("pipeline_id", "")),
        "ADDON_LANGUAGE": str(options.get("language", "vi")),
        "ADDON_LOG_LEVEL": str(options.get("log_level", "info")),
        "SPOOFOOGLE_SPEAKER_IP": str(options.get("speaker_ip", "")),
        "SPOOFOOGLE_SPEAKER_MAC": str(options.get("speaker_mac", "")),
        "ADDON_CAST_ENTITY_ID": str(options.get("cast_entity_id", "")),
        "ADDON_TTS_ENTITY_ID": str(options.get("tts_entity_id", "tts.wyoming_vietnamese_2")),
        "ADDON_CAST_MEDIA_BASE_URL": str(options.get("cast_media_base_url", "http://192.168.1.21:8101")),
    })
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)
    server = subprocess.Popen([sys.executable, "/app/server.py"], env=env)
    CHILDREN.append(server)
    native_enabled = bool(options.get("enable_native_interception", False))
    native_confirmed = bool(options.get("confirm_native_interception", False))
    print(
        f"Native interception gate: enabled={native_enabled}, confirmed={native_confirmed}",
        flush=True,
    )
    if native_enabled and native_confirmed:
        native = subprocess.Popen([sys.executable, "/app/native_runtime.py"], env=env)
        CHILDREN.append(native)
    else:
        print("Native interception is OFF; Hybrid Assist API only.", flush=True)
    try:
        while not STOP:
            if server.poll() is not None:
                raise RuntimeError(f"API server exited with code {server.returncode}")
            # Native failures are recorded in /api/native/status; management API stays up.
            time.sleep(1)
    finally:
        for proc in reversed(CHILDREN):
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
        for proc in reversed(CHILDREN):
            if proc.poll() is None:
                try:
                    proc.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

if __name__ == "__main__":
    main()
