#!/usr/bin/env python3
"""Archive regression tests; only temporary local fixtures and child Python."""
import copy
import gzip
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "development" / "tools"))
import matrixd_trace_archive as archive
import matrixd_trace_archive_reader as reader

BOOT = "00000000-0000-0000-0000-000000000001"

def event(scan=1, kind="debounce"):
    result = dict(schema="matrixd.trace.v1", kind=kind, realtime_us=1000000,
                  monotonic_us=2000000, scan=scan, row=1, col=2, confirmed="P")
    if kind == "debounce":
        result.update(new_raw=1, before=dict(raw=0, state=0, count=0, raw_since_us=0),
                      after=dict(raw=1, state=0, count=1, raw_since_us=2000000))
    else:
        result.update(primary="sent", tap="disabled", committed=True)
    return result

def line(record):
    return json.dumps(record, separators=(",", ":")).encode() + b"\n"

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.device = self.base / "device"
        self.device.mkdir()
        self.trace = self.device / "matrixd-trace.jsonl"
        self.trace.write_bytes(line(event()) + line(event(kind="dispatch")))
        self.profile = self.device / "profile.json"
        self.profile.write_text('{"id":"keyboard-ver1","password":"MUST_NOT_BE_SAVED"}')
        self.boot = self.device / "boot_id"
        self.boot.write_text(BOOT)
        self.proc = self.device / "proc"
        (self.proc / "123").mkdir(parents=True)
        (self.proc / "123/stat").write_text("123 (matrixd) S " + "0 " * 18 + "77 0\n")
        self.status = self.device / "matrixd-status.json"
        self.status.write_text(json.dumps(dict(schema="matrixd.status.v1", process=True,
            configured=True, gpio_ready=True, pid=123, logic_socket=dict(connected=True),
            diagnostic_trace=dict(enabled=True, records_queued=2, queue_dropped=0,
                records_written=2, bytes_written=self.trace.stat().st_size, rotations=0, io_errors=0),
            send_failures=0, tap_send_failures=0, password="MUST_NOT_BE_SAVED")))
        self.source = reader.ReaderSource(trace_dir=self.device, profile_path=self.profile,
            boot_path=self.boot, proc_dir=self.proc, hostname_fn=lambda: "fixture-keyboard")
        self.root = self.base / "archive"
        self.config = dict(ssh_target="fixture", expected_hostname="fixture-keyboard",
            expected_profile="keyboard-ver1", archive_root=str(self.root),
            retention_seconds=604800, max_bytes=1073741824)

    def transfer(self, state=None):
        output = []
        reader.export(dict(expected_hostname="fixture-keyboard", expected_profile="keyboard-ver1",
                           cursors=(state or {}).get("cursors", {})), source=self.source, emit=output.append)
        return archive.parse_transfer(b"".join(line(x) for x in output), self.config)

    def fetcher(self, config, state):
        return self.transfer(state), "a" * 64

    def state(self):
        return json.loads((self.root / "state.json").read_text())

    def test_capture_incremental_no_duplicates_and_private_modes(self):
        first = archive.collect(self.config, self.fetcher, now=1000)
        self.assertTrue(first["ok"])
        self.assertEqual(first["new_records"], 2)
        second = archive.collect(self.config, self.fetcher, now=1060)
        self.assertEqual(second["new_records"], 0)
        self.assertEqual(second["total_records"], 2)
        with self.trace.open("ab") as stream:
            stream.write(line(event(2)))
        third = archive.collect(self.config, self.fetcher, now=1120)
        self.assertEqual(third["new_records"], 1)
        self.assertEqual(third["total_records"], 3)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        for path in archive.chunks(self.root):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            content = gzip.decompress(path.read_bytes())
            self.assertNotIn(b"MUST_NOT_BE_SAVED", content)
            self.assertNotIn(b"password", content)

    def test_same_scan_distinct_records_survive(self):
        transfer = self.transfer()
        self.assertEqual(transfer["records"], 2)
        kinds = [p["event"]["kind"] for p in transfer["packets"] if p["type"] == "record"]
        self.assertEqual(kinds, ["debounce", "dispatch"])

    def test_rotation_incremental_continuity(self):
        archive.collect(self.config, self.fetcher, now=1000)
        with self.trace.open("ab") as stream:
            stream.write(line(event(2)))
        self.trace.rename(self.device / "matrixd-trace.1.jsonl")
        self.trace.write_bytes(line(event(3)))
        result = archive.collect(self.config, self.fetcher, now=1060)
        self.assertEqual(result["new_records"], 2)
        self.assertNotIn("source_history_rotated_out", result["warnings"])

    def test_multiple_rotations_report_possible_gap(self):
        archive.collect(self.config, self.fetcher, now=1000)
        self.trace.rename(self.device / "removed-by-fixture")
        self.trace.write_bytes(line(event(8)))
        result = archive.collect(self.config, self.fetcher, now=1060)
        self.assertIn("source_history_rotated_out", result["warnings"])

    def test_partial_record_only_consumed_once_complete(self):
        archive.collect(self.config, self.fetcher, now=1000)
        with self.trace.open("ab") as stream:
            stream.write(line(event(2))[:-1])
        self.assertEqual(archive.collect(self.config, self.fetcher, now=1060)["new_records"], 0)
        with self.trace.open("ab") as stream:
            stream.write(b"\n")
        self.assertEqual(archive.collect(self.config, self.fetcher, now=1120)["new_records"], 1)

    def test_malformed_content_never_persisted(self):
        self.trace.write_bytes(line(event()) + b'{"keycode":"MUST_NOT_BE_SAVED"}\n')
        result = archive.collect(self.config, self.fetcher, now=1000)
        self.assertIn("invalid_record", result["warnings"])
        content = gzip.decompress(archive.chunks(self.root)[0].read_bytes())
        self.assertNotIn(b"MUST_NOT_BE_SAVED", content)
        self.assertEqual(result["new_records"], 1)

    def test_host_revalidation_unknown_event_field(self):
        transfer = self.transfer()
        packet = next(p for p in transfer["packets"] if p["type"] == "record")
        packet["event"]["keycode"] = "MUST_NOT_BE_SAVED"
        with self.assertRaises(archive.ArchiveError):
            archive.parse_transfer(b"".join(line(p) for p in transfer["packets"]), self.config)

    def test_host_revalidation_boolean_type(self):
        transfer = self.transfer()
        transfer["packets"][0]["status"]["logic_socket"]["connected"] = 1
        with self.assertRaises(archive.ArchiveError):
            archive.parse_transfer(b"".join(line(p) for p in transfer["packets"]), self.config)

    def test_identity_change_at_end_rejected(self):
        transfer = self.transfer()
        transfer["packets"][-1]["identity"] = dict(transfer["header"]["identity"], hostname="wrong")
        with self.assertRaises(archive.ArchiveError):
            archive.parse_transfer(b"".join(line(p) for p in transfer["packets"]), self.config)

    def test_unknown_warning_rejected(self):
        transfer = self.transfer()
        transfer["packets"][-1]["warnings"].append("MUST_NOT_BE_SAVED")
        with self.assertRaises(archive.ArchiveError):
            archive.parse_transfer(b"".join(line(p) for p in transfer["packets"]), self.config)

    def test_backward_record_offset_rejected(self):
        transfer = self.transfer()
        packet = next(p for p in transfer["packets"] if p["type"] == "record")
        packet["end_offset"] = packet["start_offset"]
        with self.assertRaises(archive.ArchiveError):
            archive.parse_transfer(b"".join(line(p) for p in transfer["packets"]), self.config)

    def test_device_restart_and_queue_loss_flags(self):
        first = self.transfer()
        state = archive.new_state({}, first, 1000, 1)
        second = copy.deepcopy(first)
        second["header"]["identity"]["matrix_pid"] += 1
        self.assertIn("matrix_restart", archive.continuity(state, second, 1060))
        second = copy.deepcopy(first)
        second["header"]["status"]["diagnostic_trace"]["queue_dropped"] = 1
        self.assertIn("trace_queue_dropped", archive.continuity(state, second, 1060))
        second["header"]["identity"]["boot_id"] = "00000000-0000-0000-0000-000000000002"
        self.assertIn("device_reboot_gap", archive.continuity(state, second, 1060))

    def test_clock_steps_and_delayed_collection_flagged(self):
        first = self.transfer()
        state = archive.new_state({}, first, 1000, 1)
        second = copy.deepcopy(first)
        second["header"]["sample"]["realtime_us"] += 10000000
        self.assertIn("source_clock_step", archive.continuity(state, second, 1060))
        self.assertIn("host_clock_step", archive.continuity(state, first, 900))
        self.assertIn("collection_delayed", archive.continuity(state, first, 1300))

    def test_age_and_capacity_retention(self):
        archive.private_directory(self.root)
        archive.private_directory(self.root / "chunks")
        for index, timestamp in enumerate((100, 900, 1000), 1):
            p = self.root / "chunks" / (f"{index:020d}-" + "a" * 12 + ".jsonl.gz")
            p.write_bytes(b"x" * 100)
            os.utime(p, (timestamp, timestamp))
        stats = archive.prune(self.root, 1100, 500, archive.META_RESERVE + 150)
        self.assertEqual(stats["chunks"], 1)
        self.assertEqual(stats["bytes"], 100)
        self.assertEqual(stats["pruned"], 2)
        self.assertTrue(archive.chunks(self.root)[0].name.startswith(f"{3:020d}"))

    def test_age_pruning_and_pending_cleanup_even_when_offline(self):
        archive.collect(self.config, self.fetcher, now=1000)
        (self.root / ".pending.jsonl.gz").write_bytes(b"unfinished")
        def offline(config, state):
            raise archive.ArchiveError("remote_failed")
        result = archive.collect(self.config, offline, now=1000 + 604801)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "remote_failed")
        self.assertEqual(archive.chunks(self.root), [])
        self.assertFalse((self.root / ".pending.jsonl.gz").exists())

    def test_retention_preserves_foreign_files_and_symlinks(self):
        archive.private_directory(self.root)
        archive.private_directory(self.root / "chunks")
        foreign = self.root / "chunks" / "important.txt"
        foreign.write_text("keep")
        with self.assertRaises(archive.ArchiveError):
            archive.prune(self.root, 1e9, 1, 1)
        self.assertEqual(foreign.read_text(), "keep")
        foreign.unlink()
        elsewhere = self.base / "valuable"
        elsewhere.write_text("keep")
        link = self.root / "chunks" / ("00000000000000000001-" + "a" * 12 + ".jsonl.gz")
        link.symlink_to(elsewhere)
        with self.assertRaises(archive.ArchiveError):
            archive.prune(self.root, 1e9, 1, 1)
        self.assertEqual(elsewhere.read_text(), "keep")
        self.assertTrue(link.is_symlink())

    def test_crash_after_archive_before_cursor_recovers_without_duplicates(self):
        archive.collect(self.config, self.fetcher, now=1000)
        old = self.state()
        with self.trace.open("ab") as stream:
            stream.write(line(event(2)))
        transfer = self.transfer(old)
        after = archive.new_state(old, transfer, 1060, 2)
        original = archive.atomic_json
        def crash(path, value):
            if path.name == "state.json":
                raise OSError("simulated")
            return original(path, value)
        with patch.object(archive, "atomic_json", side_effect=crash):
            with self.assertRaises(OSError):
                archive.store_chunk(self.root, transfer, after, [], 1060, "a" * 64)
        self.assertEqual(self.state()["sequence"], 1)
        result = archive.collect(self.config, self.fetcher, now=1120)
        self.assertEqual(result["sequence"], 3)
        self.assertEqual(result["new_records"], 0)
        self.assertEqual(result["total_records"], 3)

    def test_bounded_command_roundtrip(self):
        code = "import sys; data=sys.stdin.buffer.read();sys.stdout.buffer.write(data)"
        value = b"test" * 50000
        result = archive.bounded_command([sys.executable, "-c", code], value)
        self.assertEqual(result, value)

    def test_bounded_command_rejects_excess_during_receipt(self):
        with patch.object(archive, "MAX_RESPONSE", 1024):
            with self.assertRaisesRegex(archive.ArchiveError, "response_too_large"):
                archive.bounded_command([sys.executable, "-c", "import sys;sys.stdout.write('x'*100000)"], b"")

    def test_bounded_command_timeout(self):
        with self.assertRaisesRegex(archive.ArchiveError, "remote_timeout"):
            archive.bounded_command([sys.executable, "-c", "import time;time.sleep(3)"], b"", timeout=0.05)

    def test_configuration_bounds_and_target_injection(self):
        p = self.base / "config.json"
        p.write_text(json.dumps(self.config))
        self.assertEqual(archive.configuration(p), self.config)
        for change in ({"ssh_target": "-oProxyCommand=bad"}, {"max_bytes": 1073741825},
                       {"retention_seconds": 604801}, {"archive_root": "relative"}):
            p.write_text(json.dumps(dict(self.config, **change)))
            with self.assertRaises(archive.ArchiveError):
                archive.configuration(p)

if __name__ == "__main__":
    unittest.main()
