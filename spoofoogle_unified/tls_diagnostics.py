"""Read-only, bounded TLS diagnostics for the Spoofoogle HA add-on.

This module never opens private keys, performs network probes, changes TLS
policy, or starts native interception. It only summarizes existing status,
worker-report and public certificate metadata.
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from pathlib import Path
from typing import Any

DATA_ROOT = Path("/data/spoofoogle")
MAX_JSON_BYTES = 256 * 1024
REPORT_KEY = re.compile(r"^[a-f0-9]{16}\.json$")

STATUS_FIELDS = (
    "state", "updated", "network_changed", "error_type", "speaker_ip",
    "interface", "host_ip", "listener_port", "enable_native_interception",
    "confirm_native_interception", "tls_bundle_validated",
)
WORKER_FIELDS = (
    "state", "mode", "started", "finished", "tls_accepted", "s3_tls_accepted",
    "tls_rejected", "audio_requests", "response_submitted", "last_host",
    "error_type", "tls_client_hello_observer_enabled",
)


def _read_json(path: Path, root: Path) -> dict[str, Any]:
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            return {}
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_JSON_BYTES:
                return {}
            data = stream.read(MAX_JSON_BYTES + 1)
        if len(data) > MAX_JSON_BYTES:
            return {}
        value = json.loads(data)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _allowlisted(value: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    result = {}
    for key in fields:
        item = value.get(key)
        if item is None or type(item) in (str, int, float, bool):
            if isinstance(item, str):
                item = item[:160]
            if type(item) is float and (item != item or abs(item) == float("inf")):
                continue
            result[key] = item
    return result


def _latest_worker_report(data_root: Path) -> tuple[dict[str, Any], str | None]:
    folder = data_root / "runtime" / "device_tests"
    try:
        candidates = [
            path for path in folder.iterdir()
            if REPORT_KEY.fullmatch(path.name) and not path.is_symlink() and path.is_file()
        ]
        candidates.sort(key=lambda path: path.stat().st_mtime_ns, reverse=True)
    except OSError:
        return {}, None
    for path in candidates[:32]:
        value = _read_json(path, data_root)
        if value:
            return value, path.stem
    return {}, None


CERT_DIR = Path("/share/spoofoogle/certs")
REQUIRED_CERT_FILES = ("leaf_chain_new3.pem", "leaf_googleapis.key.pem")


def certificate_inventory(certificate_dir: Path = CERT_DIR) -> dict[str, Any]:
    """Return a bounded inventory of filenames only; never open file contents."""
    folder = Path(certificate_dir)
    result: dict[str, Any] = {
        "ok": True,
        "mode": "read-only-certificate-inventory",
        "directory": str(folder),
        "directory_exists": False,
        "directory_is_symlink": False,
        "files": [],
        "required_files": {},
        "network_changed": False,
        "private_key_contents_read": False,
    }
    try:
        if folder.is_symlink():
            result["directory_is_symlink"] = True
            result["error"] = "Certificate directory is a symlink; refusing to inspect it."
            return result
        if not folder.exists() or not folder.is_dir():
            result["error"] = "Certificate directory does not exist or is not a directory."
            for name in REQUIRED_CERT_FILES:
                result["required_files"][name] = {"present": False, "regular_file": False}
            return result
        result["directory_exists"] = True
        entries = sorted(folder.iterdir(), key=lambda item: item.name)[:100]
        for item in entries:
            try:
                info = item.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                result["files"].append({"name": item.name, "type": "regular_file", "size_bytes": info.st_size})
            elif stat.S_ISLNK(info.st_mode):
                result["files"].append({"name": item.name, "type": "symlink"})
            elif stat.S_ISDIR(info.st_mode):
                result["files"].append({"name": item.name, "type": "directory"})
        for name in REQUIRED_CERT_FILES:
            candidate = folder / name
            try:
                info = candidate.lstat()
                regular = stat.S_ISREG(info.st_mode)
                result["required_files"][name] = {
                    "present": True,
                    "regular_file": regular,
                    "size_bytes": info.st_size if regular else None,
                    "non_empty": bool(regular and info.st_size > 0),
                }
            except OSError:
                result["required_files"][name] = {"present": False, "regular_file": False}
        result["truncated"] = len(list(folder.iterdir())) > 100
        return result
    except OSError as error:
        result["ok"] = False
        result["error"] = type(error).__name__
        return result


def build_diagnostics(data_root: Path = DATA_ROOT) -> dict[str, Any]:
    """Build a safe diagnostic snapshot from files already present on disk."""
    data_root = Path(data_root)
    app_root = data_root / "app"
    native = _allowlisted(_read_json(data_root / "native_status.json", data_root), STATUS_FIELDS)
    worker, worker_key = _latest_worker_report(data_root)
    worker_summary = _allowlisted(worker, WORKER_FIELDS)
    evidence = None
    diagnostic_error = None

    try:
        app_path = str(app_root)
        if app_path not in sys.path:
            sys.path.insert(0, app_path)
        from tls_diagnostic_evidence import report
        evidence = report(app_root, worker, time.time())
    except Exception as error:
        diagnostic_error = type(error).__name__

    return {
        "ok": True,
        "mode": "read-only-tls-diagnostics",
        "network_changed": False,
        "native_status": native or {"state": "not_started", "network_changed": False},
        "worker_report": {
            "available": bool(worker),
            "profile_key": worker_key,
            "summary": worker_summary,
        },
        "tls_evidence": evidence,
        "diagnostics_available": evidence is not None,
        "diagnostic_error_type": diagnostic_error,
        "safety": {
            "private_keys_read": False,
            "network_probes_run": False,
            "tls_policy_changed": False,
            "native_interception_started": False,
            "device_trust_proven": False,
        },
        "notes": [
            "No worker report means no observed device TLS handshake is available.",
            "Certificate metadata and protocol overlap do not prove device trust.",
            "EOF without a peer alert does not prove certificate rejection.",
        ],
    }
