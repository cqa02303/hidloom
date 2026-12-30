#!/usr/bin/env python3
"""Private host-side incremental archive of allowlisted matrix trace records."""
import argparse
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time
import uuid

import matrixd_trace_archive_reader as reader

SCHEMA = "matrixd.host-archive.v1"
MAX_RESPONSE = 24 * 1024 * 1024
RESERVE = 32 * 1024 * 1024
META_RESERVE = 256 * 1024
NAME = re.compile(r"^[0-9]{20}-[0-9a-f]{12}\.jsonl\.gz$")
ERROR_CODES = {"configuration", "unsafe_path", "state_invalid", "archive_invalid",
               "response_invalid", "remote_failed", "remote_timeout", "response_too_large",
               "storage_full", "storage_error"}
LOCAL_WARNINGS = {"initial_capture", "device_reboot_gap", "matrix_restart",
                  "source_history_rotated_out", "trace_queue_dropped", "trace_io_errors",
                  "matrix_send_failures", "matrix_tap_send_failures", "writer_counter_reset",
                  "source_clock_step", "source_clock_step_in_history", "host_clock_step",
                  "collection_delayed", "source_not_ready", "preexisting_trace_errors"}

class ArchiveError(Exception):
    pass

def encode(value):
    return (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")

def integer(value, minimum=0):
    return type(value) is int and minimum <= value <= (1 << 63) - 1

def private_directory(path):
    if path.is_symlink():
        raise ArchiveError("unsafe_path")
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not path.is_dir() or path.stat().st_uid != os.getuid():
        raise ArchiveError("unsafe_path")
    path.chmod(0o700)

def atomic_json(path, value):
    if path.is_symlink():
        raise ArchiveError("unsafe_path")
    temp = path.with_name("." + path.name + ".new")
    if temp.exists() or temp.is_symlink():
        if temp.is_symlink() or not temp.is_file() or temp.stat().st_uid != os.getuid():
            raise ArchiveError("unsafe_path")
        temp.unlink()
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(encode(value))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)

def load_json(path, default):
    if not path.exists():
        if path.is_symlink():
            raise ArchiveError("unsafe_path")
        return default
    if path.is_symlink() or not path.is_file() or path.stat().st_size > META_RESERVE:
        raise ArchiveError("state_invalid")
    try:
        return json.loads(path.read_text())
    except (ValueError, OSError):
        raise ArchiveError("state_invalid") from None

def configuration(path):
    config = load_json(path, None)
    required = {"ssh_target", "expected_hostname", "expected_profile", "archive_root",
                "retention_seconds", "max_bytes"}
    if not isinstance(config, dict) or set(config) != required:
        raise ArchiveError("configuration")
    for key in ("ssh_target", "expected_hostname", "expected_profile"):
        value = config[key]
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,127}", value):
            raise ArchiveError("configuration")
    if not isinstance(config["archive_root"], str) or not Path(config["archive_root"]).is_absolute():
        raise ArchiveError("configuration")
    if not integer(config["retention_seconds"], 60) or config["retention_seconds"] > 604800:
        raise ArchiveError("configuration")
    if not integer(config["max_bytes"], RESERVE + META_RESERVE + 1) or config["max_bytes"] > 1073741824:
        raise ArchiveError("configuration")
    return config

def chunks(root):
    folder = root / "chunks"
    result = []
    for path in folder.iterdir():
        # Never delete a foreign path or follow a symlink during retention.
        if not NAME.fullmatch(path.name):
            raise ArchiveError("unsafe_path")
        if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid():
            raise ArchiveError("unsafe_path")
        result.append(path)
    return sorted(result, key=lambda p: p.name)

def prune(root, now, retention, max_bytes, reserve=0):
    files = chunks(root)
    removed = 0
    for path in list(files):
        if now - path.stat().st_mtime > retention:
            path.unlink()
            files.remove(path)
            removed += 1
    size = sum(path.stat().st_size for path in files)
    budget = max_bytes - META_RESERVE - reserve
    while files and size > budget:
        path = files.pop(0)
        size -= path.stat().st_size
        path.unlink()
        removed += 1
    if size > budget:
        raise ArchiveError("storage_full")
    return {"chunks": len(files), "bytes": size, "pruned": removed}

def validate_identity(value, config):
    fields = {"hostname", "profile_id", "boot_id", "matrix_pid", "process_start_ticks"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ArchiveError("response_invalid")
    if value["hostname"] != config["expected_hostname"] or value["profile_id"] != config["expected_profile"]:
        raise ArchiveError("response_invalid")
    try:
        if str(uuid.UUID(value["boot_id"])) != value["boot_id"]:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ArchiveError("response_invalid") from None
    if not integer(value["matrix_pid"], 1) or not integer(value["process_start_ticks"], 1):
        raise ArchiveError("response_invalid")
    return dict(value)

def validate_status(value):
    keys = {"schema", "process", "configured", "gpio_ready", "pid", "logic_socket",
            "diagnostic_trace", "send_failures", "tap_send_failures"}
    if not isinstance(value, dict) or set(value) != keys or value["schema"] != "matrixd.status.v1":
        raise ArchiveError("response_invalid")
    if any(type(value[k]) is not bool for k in ("process", "configured", "gpio_ready")):
        raise ArchiveError("response_invalid")
    if not integer(value["pid"], 1) or any(not integer(value[k]) for k in ("send_failures", "tap_send_failures")):
        raise ArchiveError("response_invalid")
    if (not isinstance(value["logic_socket"], dict) or set(value["logic_socket"]) != {"connected"}
            or type(value["logic_socket"]["connected"]) is not bool):
        raise ArchiveError("response_invalid")
    trace = value["diagnostic_trace"]
    trace_keys = {"enabled", "records_queued", "queue_dropped", "records_written", "bytes_written", "rotations", "io_errors"}
    if not isinstance(trace, dict) or set(trace) != trace_keys or type(trace["enabled"]) is not bool:
        raise ArchiveError("response_invalid")
    if any(not integer(trace[k]) for k in trace_keys - {"enabled"}):
        raise ArchiveError("response_invalid")
    return value

def parse_transfer(data, config):
    if len(data) > MAX_RESPONSE:
        raise ArchiveError("response_too_large")
    try:
        packets = [reader.parse_json(line) for line in data.splitlines()]
    except (ValueError, TypeError, reader.ReaderError):
        raise ArchiveError("response_invalid") from None
    if len(packets) < 2 or not all(isinstance(p, dict) for p in packets):
        raise ArchiveError("response_invalid")
    header = packets[0]
    if set(header) != {"type", "schema", "identity", "sample", "status"} or header["type"] != "header" or header["schema"] != "matrixd.archive-export.v1":
        raise ArchiveError("response_invalid")
    validate_identity(header["identity"], config)
    validate_status(header["status"])
    if header["status"]["pid"] != header["identity"]["matrix_pid"]:
        raise ArchiveError("response_invalid")
    sample = header["sample"]
    if not isinstance(sample, dict) or set(sample) != {"realtime_us", "monotonic_us"} or any(not integer(v) for v in sample.values()):
        raise ArchiveError("response_invalid")
    active = None
    cursors, roles = {}, {}
    records = 0
    previous_time = None
    clock_step = False
    for packet in packets[1:-1]:
        kind = packet.get("type")
        if kind == "file":
            if active is not None or set(packet) != {"type", "file_id", "role", "size", "start_offset"}:
                raise ArchiveError("response_invalid")
            file_id = packet["file_id"]
            if (not isinstance(file_id, str) or not re.fullmatch(r"[0-9a-f-]{36}:[0-9]+:[0-9]+:[0-9a-f]{64}", file_id)
                    or not file_id.startswith(header["identity"]["boot_id"] + ":") or file_id in cursors):
                raise ArchiveError("response_invalid")
            if packet["role"] not in ("rotated", "current") or not integer(packet["size"]) or packet["size"] > 4 * 1024 * 1024:
                raise ArchiveError("response_invalid")
            if not integer(packet["start_offset"]) or packet["start_offset"] > packet["size"]:
                raise ArchiveError("response_invalid")
            active = dict(packet)
            active["position"] = packet["start_offset"]
            roles[file_id] = packet["role"]
        elif kind == "record":
            if active is None or set(packet) != {"type", "file_id", "start_offset", "end_offset", "event"} or packet["file_id"] != active["file_id"]:
                raise ArchiveError("response_invalid")
            if (not integer(packet["start_offset"]) or not integer(packet["end_offset"])
                    or not active["position"] <= packet["start_offset"] < packet["end_offset"] <= active["size"]):
                raise ArchiveError("response_invalid")
            try:
                clean = reader.validate_event(packet["event"])
            except (ValueError, TypeError, KeyError):
                raise ArchiveError("response_invalid") from None
            if clean != packet["event"]:
                raise ArchiveError("response_invalid")
            active["position"] = packet["end_offset"]
            records += 1
            point = (clean["realtime_us"], clean["monotonic_us"])
            if previous_time and abs((point[0] - previous_time[0]) - (point[1] - previous_time[1])) > 2000000:
                clock_step = True
            previous_time = point
        elif kind == "file_end":
            if active is None or set(packet) != {"type", "file_id", "next_offset", "size", "partial_tail"} or packet["file_id"] != active["file_id"]:
                raise ArchiveError("response_invalid")
            if (packet["size"] != active["size"] or not integer(packet["next_offset"])
                    or not active["position"] <= packet["next_offset"] <= active["size"] or type(packet["partial_tail"]) is not bool):
                raise ArchiveError("response_invalid")
            cursors[packet["file_id"]] = packet["next_offset"]
            active = None
        else:
            raise ArchiveError("response_invalid")
    end = packets[-1]
    if active is not None or set(end) != {"type", "warnings", "invalid_records", "partial_files", "identity"} or end["type"] != "end":
        raise ArchiveError("response_invalid")
    if end["identity"] != header["identity"] or not integer(end["invalid_records"]) or not integer(end["partial_files"]):
        raise ArchiveError("response_invalid")
    if not isinstance(end["warnings"], list) or any(w not in reader.WARNING_CODES for w in end["warnings"]):
        raise ArchiveError("response_invalid")
    return {"packets": packets, "header": header, "cursors": cursors, "roles": roles,
            "records": records, "warnings": list(end["warnings"]),
            "clock_step": clock_step}

def continuity(state, transfer, now):
    warnings = set(transfer["warnings"])
    header = transfer["header"]
    identity = header["identity"]
    status = header["status"]
    trace = status["diagnostic_trace"]
    if not state:
        warnings.add("initial_capture")
        if trace["queue_dropped"] or trace["io_errors"]:
            warnings.add("preexisting_trace_errors")
    else:
        if now < state["collected_at"] - 2:
            warnings.add("host_clock_step")
        elif now - state["collected_at"] > 150:
            warnings.add("collection_delayed")
        previous = state["identity"]
        same_boot = previous["boot_id"] == identity["boot_id"]
        if not same_boot:
            warnings.add("device_reboot_gap")
        else:
            producer_same = all(previous[k] == identity[k] for k in ("matrix_pid", "process_start_ticks"))
            if not producer_same:
                warnings.add("matrix_restart")
            last_id = state.get("last_source_file_id")
            if last_id and last_id not in transfer["cursors"]:
                empty_replaced = state["cursors"].get(last_id) == 0 and any(
                    key.rsplit(":", 1)[0] == last_id.rsplit(":", 1)[0] for key in transfer["cursors"])
                if not empty_replaced:
                    warnings.add("source_history_rotated_out")
            before = state["sample"]
            after = header["sample"]
            if abs((after["realtime_us"] - before["realtime_us"]) - (after["monotonic_us"] - before["monotonic_us"])) > 2000000:
                warnings.add("source_clock_step")
            if producer_same:
                old = state["source_status"]["diagnostic_trace"]
                for key, warning in (("queue_dropped", "trace_queue_dropped"), ("io_errors", "trace_io_errors")):
                    if trace[key] > old[key]:
                        warnings.add(warning)
                    elif trace[key] < old[key]:
                        warnings.add("writer_counter_reset")
                for key, warning in (("send_failures", "matrix_send_failures"), ("tap_send_failures", "matrix_tap_send_failures")):
                    if status[key] > state["source_status"][key]:
                        warnings.add(warning)
    if transfer["clock_step"]:
        warnings.add("source_clock_step_in_history")
    if not all((status["process"], status["configured"], status["gpio_ready"],
                status["logic_socket"]["connected"], trace["enabled"])):
        warnings.add("source_not_ready")
    return sorted(warnings)

def new_state(previous, transfer, now, sequence):
    header = transfer["header"]
    order = list(transfer["cursors"])
    preferred = [k for k in order if transfer["roles"][k] == "current"]
    return {"schema": SCHEMA, "sequence": sequence, "collected_at": now,
            "identity": header["identity"], "sample": header["sample"],
            "source_status": header["status"], "cursors": transfer["cursors"],
            "last_source_file_id": (preferred or order or [None])[-1],
            "total_records": previous.get("total_records", 0) + transfer["records"]}

def validate_state(state):
    if state == {}:
        return state
    expected = {"schema", "sequence", "collected_at", "identity", "sample", "source_status", "cursors", "last_source_file_id", "total_records"}
    if not isinstance(state, dict) or set(state) != expected or state["schema"] != SCHEMA:
        raise ArchiveError("state_invalid")
    if not integer(state["sequence"], 1) or not integer(state["total_records"]) or not isinstance(state["collected_at"], (float, int)):
        raise ArchiveError("state_invalid")
    if not isinstance(state["cursors"], dict) or len(state["cursors"]) > 2 or any(not integer(v) for v in state["cursors"].values()):
        raise ArchiveError("state_invalid")
    return state

def recover(root, state):
    files = chunks(root)
    if not files:
        return state
    latest = files[-1]
    sequence = int(latest.name.split("-")[0])
    if sequence <= state.get("sequence", 0):
        return state
    last = None
    size = 0
    try:
        with gzip.open(latest, "rb") as stream:
            for line in stream:
                size += len(line)
                if size > MAX_RESPONSE + META_RESERVE:
                    raise ArchiveError("archive_invalid")
                last = json.loads(line)
    except (OSError, ValueError):
        raise ArchiveError("archive_invalid") from None
    if not isinstance(last, dict) or set(last) != {"type", "state_after"} or last["type"] != "commit":
        raise ArchiveError("archive_invalid")
    recovered = validate_state(last["state_after"])
    if recovered["sequence"] != sequence:
        raise ArchiveError("archive_invalid")
    atomic_json(root / "state.json", recovered)
    return recovered

def store_chunk(root, transfer, state_after, warnings, now, reader_hash):
    name = f"{state_after['sequence']:020d}-{uuid.uuid4().hex[:12]}.jsonl.gz"
    target = root / "chunks" / name
    temp = root / ".pending.jsonl.gz"
    if temp.exists() or temp.is_symlink():
        if temp.is_symlink() or not temp.is_file() or temp.stat().st_uid != os.getuid():
            raise ArchiveError("unsafe_path")
        temp.unlink()
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0, compresslevel=6) as zipped:
                zipped.write(encode({"type": "archive", "schema": SCHEMA, "collected_at": now,
                                     "sequence": state_after["sequence"], "warnings": warnings,
                                     "reader_sha256": reader_hash}))
                for packet in transfer["packets"]:
                    zipped.write(encode(packet))
                zipped.write(encode({"type": "commit", "state_after": state_after}))
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(temp, target)
        os.utime(target, (now, now))
        # Commit chunk before cursor. recover() repairs the cursor after a crash here.
        directory = os.open(root / "chunks", os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        atomic_json(root / "state.json", state_after)
    except Exception:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    return target.name

def fetch(config, state):
    request = {"expected_hostname": config["expected_hostname"],
               "expected_profile": config["expected_profile"], "cursors": state.get("cursors", {})}
    source = Path(reader.__file__).read_text()
    program = "REQUEST = " + repr(request) + "\n" + source
    command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "UpdateHostKeys=no", "-o", "ConnectTimeout=6",
               "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
               "-o", "ControlMaster=no", "-o", "ControlPath=none",
               config["ssh_target"], "sudo -n nice -n 15 python3 -B -"]
    data = bounded_command(command, program.encode(), timeout=35)
    return parse_transfer(data, config), hashlib.sha256(source.encode()).hexdigest()

def bounded_command(command, program, timeout=35):
    """Bound stdout during receipt, including a failed or unexpected remote process."""
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL)
    except OSError:
        raise ArchiveError("remote_failed") from None
    output = bytearray()
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as poll:
            for stream in (process.stdin, process.stdout):
                os.set_blocking(stream.fileno(), False)
            poll.register(process.stdin, selectors.EVENT_WRITE)
            poll.register(process.stdout, selectors.EVENT_READ)
            pending = memoryview(program)
            while poll.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ArchiveError("remote_timeout")
                for key, mask in poll.select(min(remaining, 0.5)):
                    if key.fileobj is process.stdin:
                        try:
                            written = os.write(process.stdin.fileno(), pending[:8192])
                            pending = pending[written:]
                        except BrokenPipeError:
                            pending = memoryview(b"")
                        if not pending:
                            poll.unregister(process.stdin)
                            process.stdin.close()
                    else:
                        part = os.read(process.stdout.fileno(), 65536)
                        if not part:
                            poll.unregister(process.stdout)
                            process.stdout.close()
                        else:
                            if len(output) + len(part) > MAX_RESPONSE:
                                raise ArchiveError("response_too_large")
                            output.extend(part)
            try:
                code = process.wait(timeout=max(0.001, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                raise ArchiveError("remote_timeout") from None
        if code:
            raise ArchiveError("remote_failed")
        return bytes(output)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)
        for stream in (process.stdin, process.stdout):
            if stream and not stream.closed:
                stream.close()

def clear_pending(root):
    pending = root / ".pending.jsonl.gz"
    if pending.exists() or pending.is_symlink():
        if pending.is_symlink() or not pending.is_file() or pending.stat().st_uid != os.getuid():
            raise ArchiveError("unsafe_path")
        pending.unlink()

def collect(config, fetcher=fetch, now=None):
    os.umask(0o077)
    now = time.time() if now is None else now
    root = Path(config["archive_root"])
    private_directory(root)
    private_directory(root / "chunks")
    lock_fd = os.open(root / "collect.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"ok": True, "skipped": "already_running"}
        previous_status = load_json(root / "status.json", {})
        try:
            clear_pending(root)
            storage = prune(root, now, config["retention_seconds"], config["max_bytes"], RESERVE)
            state = recover(root, validate_state(load_json(root / "state.json", {})))
            free = os.statvfs(root).f_bavail * os.statvfs(root).f_frsize
            if free < RESERVE + META_RESERVE:
                raise ArchiveError("storage_full")
            transfer, reader_hash = fetcher(config, state)
            warnings = continuity(state, transfer, now)
            sequence = state.get("sequence", 0) + 1
            after = new_state(state, transfer, now, sequence)
            chunk = store_chunk(root, transfer, after, warnings, now, reader_hash)
            storage_after = prune(root, now, config["retention_seconds"], config["max_bytes"])
            result = {"schema": SCHEMA, "ok": True, "last_attempt": now, "last_success": now,
                      "consecutive_failures": 0, "sequence": sequence, "new_records": transfer["records"],
                      "total_records": after["total_records"], "chunk": chunk, "warnings": warnings,
                      "stored_chunks": storage_after["chunks"], "stored_bytes": storage_after["bytes"],
                      "pruned_chunks": storage["pruned"] + storage_after["pruned"],
                      "source_identity": after["identity"], "source_status": after["source_status"],
                      "retention_seconds": config["retention_seconds"], "max_bytes": config["max_bytes"]}
            atomic_json(root / "status.json", result)
            return result
        except (ArchiveError, OSError) as exc:
            code = str(exc) if isinstance(exc, ArchiveError) and str(exc) in ERROR_CODES else "storage_error"
            result = {"schema": SCHEMA, "ok": False, "last_attempt": now,
                      "last_success": previous_status.get("last_success"),
                      "consecutive_failures": previous_status.get("consecutive_failures", 0) + 1,
                      "error": code, "retention_seconds": config["retention_seconds"],
                      "max_bytes": config["max_bytes"]}
            atomic_json(root / "status.json", result)
            return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("collect", "status"))
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    try:
        config = configuration(args.config)
        if args.action == "status":
            result = load_json(Path(config["archive_root"]) / "status.json", {"ok": False, "error": "no_capture"})
        else:
            result = collect(config)
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok") else 1
    except (ArchiveError, OSError, ValueError):
        print(json.dumps({"ok": False, "error": "configuration_or_storage"}))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
