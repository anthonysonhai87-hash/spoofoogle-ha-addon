"""Single-speaker native runtime supervisor for the HA add-on."""
from __future__ import annotations
import json, os, signal, socket, subprocess, sys, threading, time, traceback
from pathlib import Path

DATA_ROOT = Path("/data/spoofoogle")
APP_ROOT = DATA_ROOT / "app"
STATUS_PATH = DATA_ROOT / "native_status.json"
STOP = threading.Event()
CHILDREN = {}

def status(state, **details):
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = STATUS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"state": state, "updated": time.time(), **details}, indent=2), encoding="utf-8")
    tmp.replace(STATUS_PATH)

def stop_handler(_sig, _frame):
    STOP.set()

def check_listener_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("0.0.0.0", 443))
    except OSError as err:
        raise RuntimeError("Host TCP port 443 is already in use") from err
    finally:
        sock.close()

def prepare_network(options):
    sys.path.insert(0, str(APP_ROOT))
    from network_environment import detect, normalize, verify_peer, verify_router
    network = detect()
    network["mini_ip"] = str(options["speaker_ip"]).strip()
    network["mini_mac"] = str(options["speaker_mac"]).strip().lower()
    network = normalize(network, require_legacy=True)
    APP_ROOT.mkdir(parents=True, exist_ok=True)
    path = APP_ROOT / "linux_network.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(network, indent=2), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)
    deployment = APP_ROOT / "deployment.json"
    deployment.write_text(json.dumps({"legacy_primary": True, "legacy_primary_enabled": True, "max_speakers": 1}), encoding="utf-8")
    deployment.chmod(0o600)
    verify_peer(network, network["mini_ip"], network["mini_mac"])
    verify_router(network)
    with socket.create_connection((network["mini_ip"], 8009), timeout=3):
        pass
    return network

def stop_process(process, sig=signal.SIGTERM, timeout=20):
    if process is None or process.poll() is not None:
        return True
    process.send_signal(sig)
    try:
        process.wait(timeout=timeout)
        return True
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
        return False

def cleanup():
    # Stop forwarder first; its finally block restores the real router ARP.
    network_clean = stop_process(CHILDREN.get("network"), signal.SIGTERM, 25)
    nft_clean = True
    try:
        sys.path.insert(0, str(APP_ROOT))
        import linux_network
        linux_network.remove_rules()
    except Exception:
        nft_clean = False
        print("Scoped nftables cleanup failed", file=sys.stderr)
        traceback.print_exc()
    # SIGINT lets offline_bot execute its listener/engine finally block.
    stop_process(CHILDREN.get("listener"), signal.SIGINT, 12)
    (APP_ROOT / "offline_ready.json").unlink(missing_ok=True)
    return network_clean and nft_clean

def run_native(options):
    status("starting", network_changed=False)
    if not options.get("enable_native_interception", False):
        status("disabled", network_changed=False)
        return
    if not options.get("confirm_native_interception", False):
        status("blocked", network_changed=False, error="Separate interception confirmation is required.")
        raise RuntimeError("Native interception requires confirm_native_interception=true")
    if not os.environ.get("SUPERVISOR_TOKEN") or not options.get("pipeline_id"):
        raise RuntimeError("Supervisor token or Assist pipeline is missing")
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop_handler)
    check_listener_port()
    network = prepare_network(options)
    status("preflight_passed", network_changed=False, speaker_ip=network["mini_ip"],
           interface=network["interface"], host_ip=network["local_ip"],
           warning="Pinned upstream forwarder does not isolate IPv6.")
    env = os.environ.copy()
    env["SPOOFOOGLE_HA_ASSIST"] = "1"
    env["SPOOFOOGLE_HA_URL"] = "http://supervisor/core"
    env["ADDON_PIPELINE_ID"] = str(options["pipeline_id"])
    listener = subprocess.Popen([sys.executable, str(APP_ROOT / "offline_bot.py"),
        "--port", "443", "--seconds", "0", "--playback", "native"], cwd=str(APP_ROOT), env=env)
    CHILDREN["listener"] = listener
    try:
        ready_path = APP_ROOT / "offline_ready.json"
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline and not STOP.is_set():
            if listener.poll() is not None:
                raise RuntimeError(f"Native voice listener exited with code {listener.returncode}")
            try:
                ready = json.loads(ready_path.read_text(encoding="utf-8"))
                if ready.get("pid") == listener.pid and ready.get("port") == 443 and ready.get("mode") == "native":
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.25)
        else:
            raise RuntimeError("Native voice listener did not become ready in 75 seconds")
        network_proc = subprocess.Popen([sys.executable, str(APP_ROOT / "linux_network.py"), "--run"],
            cwd=str(APP_ROOT), env=env)
        CHILDREN["network"] = network_proc
        time.sleep(2)
        if network_proc.poll() is not None:
            raise RuntimeError(f"Network forwarder exited with code {network_proc.returncode}")
        status("active", network_changed=True, speaker_ip=network["mini_ip"],
               interface=network["interface"], host_ip=network["local_ip"], listener_port=443,
               warning="IPv6 is not isolated by the pinned upstream forwarder.")
        while not STOP.wait(1):
            if listener.poll() is not None:
                raise RuntimeError(f"Native voice listener exited with code {listener.returncode}")
            if network_proc.poll() is not None:
                raise RuntimeError(f"Network forwarder exited with code {network_proc.returncode}")
    finally:
        status("stopping", network_changed=True, speaker_ip=network["mini_ip"])
        clean = cleanup()
        status("stopped" if clean else "recovery_required",
               network_changed=not clean, speaker_ip=network["mini_ip"],
               error=None if clean else "Forwarder did not exit cleanly or scoped nftables cleanup failed.")

def main():
    options = json.loads(Path("/data/options.json").read_text(encoding="utf-8"))
    try:
        run_native(options)
    except Exception as err:
        try:
            previous = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
            network_changed = bool(previous.get("network_changed", False))
        except (OSError, ValueError):
            network_changed = False
        status("recovery_required" if network_changed else "error",
               network_changed=network_changed, error_type=type(err).__name__, error=str(err))
        raise

if __name__ == "__main__":
    main()
