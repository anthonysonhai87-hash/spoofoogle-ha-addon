"""Single-speaker native runtime supervisor for the HA add-on."""
from __future__ import annotations
import json, os, signal, socket, ssl, subprocess, sys, threading, time, traceback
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

def prepare_certificates(options):
    """Copy the private TLS bundle from the read-only HA share mount."""
    share_root = Path("/share").resolve()
    configured = Path(str(options.get("certificate_dir", "/share/spoofoogle/certs")))
    if not configured.is_absolute():
        raise RuntimeError("certificate_dir must be an absolute path under /share")
    try:
        source = configured.resolve(strict=True)
    except OSError as err:
        raise RuntimeError("TLS certificate folder is missing; expected /share/spoofoogle/certs") from err
    if not source.is_relative_to(share_root) or source == share_root:
        raise RuntimeError("certificate_dir must point to a subfolder inside /share")
    names = ("leaf_chain_new3.pem", "leaf_googleapis.key.pem")
    for name in names:
        candidate = source / name
        if candidate.is_symlink() or not candidate.is_file():
            raise RuntimeError(f"TLS bundle is incomplete: missing regular file {source / name}")
        if candidate.stat().st_size == 0:
            raise RuntimeError(f"TLS bundle file is empty: {source / name}")
    destination = APP_ROOT / "assets" / "certs"
    destination.mkdir(parents=True, exist_ok=True)
    chain_path = destination / names[0]
    key_path = destination / names[1]
    for source_path, target_path, mode in ((source / names[0], chain_path, 0o644), (source / names[1], key_path, 0o600)):
        temporary = target_path.with_suffix(target_path.suffix + ".tmp")
        temporary.write_bytes(source_path.read_bytes())
        temporary.chmod(mode)
        temporary.replace(target_path)
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(chain_path), str(key_path))
    except (OSError, ssl.SSLError) as err:
        raise RuntimeError("TLS certificate and private key could not be loaded or do not match") from err
    return {"certificate": str(chain_path), "private_key": "present", "validated": True}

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
    print(
        "Native network detected: "
        f"interface={network.get('interface')} local_ip={network.get('local_ip')} "
        f"subnet={network.get('subnet')} router_ip={network.get('router_ip')}",
        flush=True,
    )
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
    native_enabled = bool(options.get("enable_native_interception", False))
    native_confirmed = bool(options.get("confirm_native_interception", False))
    if not (native_enabled and native_confirmed):
        status(
            "disabled",
            network_changed=False,
            enable_native_interception=native_enabled,
            confirm_native_interception=native_confirmed,
            message="Both native switches must be enabled; Hybrid Assist remains available.",
        )
        print(
            "Native interception is disabled because both confirmation switches are not ON.",
            flush=True,
        )
        return
    if not os.environ.get("SUPERVISOR_TOKEN") or not options.get("pipeline_id"):
        raise RuntimeError("Supervisor token or Assist pipeline is missing")
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop_handler)
    certs = prepare_certificates(options)
    status("certificates_ready", network_changed=False, tls_bundle_validated=True)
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
