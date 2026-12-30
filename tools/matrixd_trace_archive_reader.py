#!/usr/bin/env python3
"""Stream allowlisted matrix trace records over stdout without device writes.

The collector prepends a REQUEST dictionary to this source and sends it to
`sudo -n nice -n 15 python3 -` over SSH. No source-provided text is included in
errors. Imports and fixture-backed export() calls have no device side effects.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
import time

SCHEMA = "matrixd.archive-export.v1"
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_LINE_BYTES = 2048
MAX_METADATA_BYTES = 64 * 1024
WARNING_CODES = frozenset({
    "cursor_invalid", "invalid_record", "trace_missing", "current_trace_missing",
    "trace_unreadable", "trace_oversize", "trace_inventory_changed",
    "trace_disabled", "trace_empty_identity", "source_counter_warning",
})
ERROR_CODES = frozenset({
    "invalid_request", "identity_mismatch", "identity_changed",
    "metadata_unavailable", "metadata_invalid", "reader_failed",
})

class ReaderError(Exception):
    """Only a fixed code, never a path, record, or exception payload."""

    def __init__(self, code):
        super().__init__(code if code in ERROR_CODES else "reader_failed")

def integer(value, low=0, high=(1 << 64) - 1):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid_integer")
    return value

def boolean(value):
    if type(value) is not bool:
        raise ValueError("invalid_boolean")
    return value

def exact_keys(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError("invalid_keys")

def member(value, allowed):
    if type(value) is not str or value not in allowed:
        raise ValueError("invalid_enum")
    return value

def validate_event(value):
    """Return a fresh strict structural record; reject unknown and missing keys."""
    common = {"schema", "kind", "realtime_us", "monotonic_us",
              "scan", "row", "col", "confirmed"}
    if type(value) is not dict:
        raise ValueError("invalid_event")
    kind = member(value.get("kind"), {"debounce", "dispatch"})
    extras = {"new_raw", "before", "after"} if kind == "debounce" else {
        "primary", "tap", "committed"}
    exact_keys(value, common | extras)
    result = {
        "schema": member(value["schema"], {"matrixd.trace.v1"}),
        "kind": kind,
        "realtime_us": integer(value["realtime_us"], high=(1 << 63) - 1),
        "monotonic_us": integer(value["monotonic_us"], high=(1 << 63) - 1),
        "scan": integer(value["scan"]),
        "row": integer(value["row"], high=255),
        "col": integer(value["col"], high=255),
        "confirmed": member(value["confirmed"], {"P", "R", "-"} if kind == "debounce" else {"P", "R"}),
    }
    if kind == "debounce":
        result["new_raw"] = integer(value["new_raw"], high=1)
        for name in ("before", "after"):
            source = value[name]
            exact_keys(source, {"raw", "state", "count", "raw_since_us"})
            result[name] = {
                "raw": integer(source["raw"], high=1),
                "state": integer(source["state"], high=1),
                "count": integer(source["count"], high=255),
                "raw_since_us": integer(source["raw_since_us"], high=(1 << 63) - 1),
            }
    else:
        result.update(
            primary=member(value["primary"], {"sent", "failed", "startup_quiet"}),
            tap=member(value["tap"], {"sent", "failed", "not_attempted", "disabled", "disconnected"}),
            committed=boolean(value["committed"]),
        )
    return result

def validate_status(value):
    """Select only status booleans and counters; never forward paths or extras."""
    if type(value) is not dict or value.get("schema") != "matrixd.status.v1":
        raise ValueError("invalid_status")
    trace = value["diagnostic_trace"]
    logic = value["logic_socket"]
    if type(trace) is not dict or type(logic) is not dict:
        raise ValueError("invalid_status")
    return {
        "schema": "matrixd.status.v1",
        "process": boolean(value["process"]),
        "configured": boolean(value["configured"]),
        "gpio_ready": boolean(value["gpio_ready"]),
        "pid": integer(value["pid"], low=1, high=(1 << 31) - 1),
        "logic_socket": {"connected": boolean(logic["connected"])},
        "diagnostic_trace": dict(
            enabled=boolean(trace["enabled"]),
            **{key: integer(trace[key]) for key in (
                "records_queued", "queue_dropped", "records_written",
                "bytes_written", "rotations", "io_errors")}
        ),
        "send_failures": integer(value["send_failures"]),
        "tap_send_failures": integer(value["tap_send_failures"]),
    }

def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result

def parse_json(data):
    return json.loads(data, object_pairs_hook=reject_duplicate_keys)

class ReaderSource:
    """Fixed production sources, with explicit fixture injection for local tests."""

    def __init__(self, trace_dir=Path("/run/hidloom"),
                 profile_path=Path("/mnt/p3/device_profile.json"),
                 boot_path=Path("/proc/sys/kernel/random/boot_id"),
                 proc_dir=Path("/proc"), hostname_fn=socket.gethostname):
        self.trace_dir = Path(trace_dir)
        self.profile_path = Path(profile_path)
        self.boot_path = Path(boot_path)
        self.proc_dir = Path(proc_dir)
        self.hostname_fn = hostname_fn

    def metadata(self, path):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                data = stream.read(MAX_METADATA_BYTES + 1)
            if len(data) > MAX_METADATA_BYTES:
                raise ReaderError("metadata_invalid")
            return data
        except OSError:
            raise ReaderError("metadata_unavailable") from None

    def boot_id(self):
        try:
            value = self.metadata(self.boot_path).decode("ascii").strip()
            if not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", value):
                raise ValueError()
            return value
        except (UnicodeError, ValueError):
            raise ReaderError("metadata_invalid") from None

    def identity(self, request):
        hostname = self.hostname_fn()
        if hostname != request["expected_hostname"]:
            raise ReaderError("identity_mismatch")
        try:
            profile = parse_json(self.metadata(self.profile_path))
            if type(profile) is not dict or profile.get("id") != request["expected_profile"]:
                raise ReaderError("identity_mismatch")
            boot = self.boot_id()
            status_value = validate_status(parse_json(
                self.metadata(self.trace_dir / "matrixd-status.json")))
            pid = status_value["pid"]
            fields = self.metadata(self.proc_dir / str(pid) / "stat").decode("ascii").rsplit(") ", 1)[1].split()
            start_ticks = integer(int(fields[19]))
            identity = dict(hostname=hostname, profile_id=request["expected_profile"],
                            boot_id=boot, matrix_pid=pid, process_start_ticks=start_ticks)
            return identity, status_value
        except (KeyError, IndexError, UnicodeError, TypeError, ValueError):
            raise ReaderError("metadata_invalid") from None

    def open_trace(self, path):
        return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)

    def paths(self):
        return (("rotated", self.trace_dir / "matrixd-trace.1.jsonl"),
                ("current", self.trace_dir / "matrixd-trace.jsonl"))

def validate_request(request):
    try:
        exact_keys(request, {"expected_hostname", "expected_profile", "cursors"})
        for key in ("expected_hostname", "expected_profile"):
            value = request[key]
            if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
                raise ValueError()
        if type(request["cursors"]) is not dict or len(request["cursors"]) > 32:
            raise ValueError()
        for key, value in request["cursors"].items():
            if type(key) is not str or len(key) > 256 or not re.fullmatch(r"[a-z0-9:-]+", key):
                raise ValueError()
            integer(value, high=MAX_FILE_BYTES)
    except (KeyError, ValueError, TypeError):
        raise ReaderError("invalid_request") from None

def bounded_lines(fd, size, start):
    """Yield (start,end,line-or-None,complete) without accumulating long lines."""
    with os.fdopen(os.dup(fd), "rb", buffering=4096) as stream:
        stream.seek(start)
        position = start
        while position < size:
            record_start = position
            part = stream.readline(min(MAX_LINE_BYTES + 1, size - position))
            if not part:
                return
            position += len(part)
            data = part if len(part) <= MAX_LINE_BYTES else None
            complete = part.endswith(b"\n")
            while not complete and position < size:
                # A chunk without newline is at the cap (or the actual EOF).
                # Continuing means this record cannot meet the line limit.
                data = None
                part = stream.readline(min(MAX_LINE_BYTES + 1, size - position))
                if not part:
                    break
                position += len(part)
                complete = part.endswith(b"\n")
            yield record_start, position, data, complete
            if not complete:
                return

def export(request, source=None, emit=None):
    """Export one bounded snapshot; no final end packet on identity failure."""
    validate_request(request)
    source = source or ReaderSource()
    emit = emit or emit_json
    identity, status_value = source.identity(request)
    warnings = set()
    if not status_value["diagnostic_trace"]["enabled"]:
        warnings.add("trace_disabled")
    if any(status_value["diagnostic_trace"][key] for key in ("queue_dropped", "io_errors")):
        warnings.add("source_counter_warning")
    handles = []
    try:
        # Hold both descriptors before reading. Renames cannot invalidate open
        # handles; a repeated inode is emitted only once.
        seen = set()
        for role, path in source.paths():
            try:
                fd = source.open_trace(path)
            except FileNotFoundError:
                if role == "current":
                    warnings.add("current_trace_missing")
                continue
            except OSError:
                warnings.add("trace_unreadable")
                continue
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode):
                    warnings.add("trace_unreadable")
                    continue
                if not 0 <= info.st_size <= MAX_FILE_BYTES:
                    warnings.add("trace_oversize")
                    continue
                inode = (info.st_dev, info.st_ino)
                if inode in seen:
                    warnings.add("trace_inventory_changed")
                    continue
                seen.add(inode)
                handles.append((role, path, fd, info))
                fd = None
            finally:
                if fd is not None:
                    os.close(fd)
        if not handles:
            warnings.add("trace_missing")
        # A rotation while the descriptors were opened is visible here. Preserve
        # the captured data but mark continuity uncertain for host-side handling.
        for role, path, fd, info in handles:
            try:
                named = os.stat(path, follow_symlinks=False)
                if (named.st_dev, named.st_ino) != (info.st_dev, info.st_ino):
                    warnings.add("trace_inventory_changed")
            except OSError:
                warnings.add("trace_inventory_changed")
        emit(dict(type="header", schema=SCHEMA, identity=identity,
                  sample=dict(realtime_us=time.time_ns() // 1000,
                              monotonic_us=time.monotonic_ns() // 1000),
                  status=status_value))
        invalid_records = 0
        partial_files = 0
        for role, path, fd, info in handles:
            prefix = os.pread(fd, min(MAX_LINE_BYTES, info.st_size), 0)
            first_end = prefix.find(b"\n")
            if first_end < 0:
                first_line = b""
                warnings.add("trace_empty_identity")
            else:
                first_line = prefix[:first_end + 1]
            digest = hashlib.sha256(first_line).hexdigest()
            file_id = "%s:%d:%d:%s" % (identity["boot_id"], info.st_dev, info.st_ino, digest)
            start = request["cursors"].get(file_id, 0)
            if start > info.st_size or (start and os.pread(fd, 1, start - 1) != b"\n"):
                warnings.add("cursor_invalid")
                start = 0
            emit(dict(type="file", file_id=file_id, role=role,
                      size=info.st_size, start_offset=start))
            next_offset = start
            partial = False
            for line_start, line_end, data, complete in bounded_lines(fd, info.st_size, start):
                if not complete:
                    partial = True
                    partial_files += 1
                    break
                next_offset = line_end
                try:
                    if data is None:
                        raise ValueError()
                    value = validate_event(parse_json(data))
                except (UnicodeError, ValueError, TypeError, KeyError, RecursionError):
                    invalid_records += 1
                    warnings.add("invalid_record")
                    continue
                emit(dict(type="record", file_id=file_id, start_offset=line_start,
                          end_offset=line_end, event=value))
            # Truncation under an open descriptor also invalidates continuity.
            if os.fstat(fd).st_size < info.st_size:
                warnings.add("trace_inventory_changed")
            emit(dict(type="file_end", file_id=file_id, next_offset=next_offset,
                      size=info.st_size, partial_tail=partial))
        final_identity, unused_status = source.identity(request)
        if final_identity != identity:
            raise ReaderError("identity_changed")
        emit(dict(type="end", warnings=sorted(warnings), invalid_records=invalid_records,
                  partial_files=partial_files, identity=identity))
    finally:
        for unused_role, unused_path, fd, unused_info in handles:
            os.close(fd)

def emit_json(value):
    sys.stdout.write(json.dumps(value, separators=(",", ":"), ensure_ascii=True) + "\n")

def main():
    try:
        export(globals().get("REQUEST"))
        return 0
    except ReaderError as exc:
        emit_json(dict(type="error", code=str(exc)))
        return 2
    except BrokenPipeError:
        return 2
    except Exception:
        emit_json(dict(type="error", code="reader_failed"))
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
