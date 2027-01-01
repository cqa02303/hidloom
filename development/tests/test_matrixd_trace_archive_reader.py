#!/usr/bin/env python3
"""Exercise the bounded SSH reader entirely against temporary local fixtures."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "matrixd_trace_archive_reader", ROOT / "development/tools/matrixd_trace_archive_reader.py")
reader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reader)

BOOT = "00000000-0000-0000-0000-000000000001"

def event(scan=1, kind="debounce"):
    result = dict(schema="matrixd.trace.v1", kind=kind, realtime_us=1000,
                  monotonic_us=2000, scan=scan, row=1, col=2, confirmed="P")
    if kind == "debounce":
        result.update(new_raw=1,
                      before=dict(raw=0, state=0, count=0, raw_since_us=0),
                      after=dict(raw=1, state=0, count=1, raw_since_us=2000))
    else:
        result.update(primary="sent", tap="disabled", committed=True)
    return result

def line(value):
    return json.dumps(value, separators=(",", ":")).encode() + b"\n"

class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.trace = self.root / "matrixd-trace.jsonl"
        self.rotated = self.root / "matrixd-trace.1.jsonl"
        self.profile = self.root / "profile.json"
        self.boot = self.root / "boot_id"
        self.status = self.root / "matrixd-status.json"
        self.proc = self.root / "proc"
        (self.proc / "123").mkdir(parents=True)
        # comm may contain spaces and parentheses; field 22 is starttime.
        (self.proc / "123/stat").write_text("123 (matrixd worker) S " + "0 " * 18 + "77 0\n")
        self.profile.write_text('{"id":"keyboard-ver1","private":"do not export"}')
        self.boot.write_text(BOOT + "\n")
        self.status_value = dict(schema="matrixd.status.v1", process=True,
            configured=True, gpio_ready=True, pid=123,
            logic_socket=dict(connected=True, path="/private/socket"),
            diagnostic_trace=dict(enabled=True, records_queued=0, queue_dropped=0,
                records_written=0, bytes_written=0, rotations=0, io_errors=0,
                path="/private/trace"),
            send_failures=0, tap_send_failures=0, secret="never export")
        self.status.write_text(json.dumps(self.status_value))
        self.source = reader.ReaderSource(trace_dir=self.root, profile_path=self.profile,
            boot_path=self.boot, proc_dir=self.proc, hostname_fn=lambda: "fixture-keyboard")
        self.request = dict(expected_hostname="fixture-keyboard",
                            expected_profile="keyboard-ver1", cursors={})

    def collect(self, request=None, source=None):
        output = []
        reader.export(request or self.request, source=source or self.source, emit=output.append)
        return output

    def events(self, output):
        return [x["event"] for x in output if x["type"] == "record"]

    def cursors(self, output):
        return {x["file_id"]: x["next_offset"] for x in output if x["type"] == "file_end"}

    def test_schema_and_status_privacy(self):
        self.trace.write_bytes(line(event()))
        output = self.collect()
        self.assertEqual(self.events(output), [event()])
        self.assertNotIn("private", json.dumps(output))
        self.assertNotIn("secret", json.dumps(output))
        self.assertEqual(output[0]["identity"]["process_start_ticks"], 77)
        self.assertEqual(output[-1]["type"], "end")

    def test_same_timestamp_and_scan_distinct_events_preserved(self):
        self.trace.write_bytes(line(event()) + line(event(kind="dispatch")))
        self.assertEqual(len(self.events(self.collect())), 2)

    def test_incremental_append(self):
        self.trace.write_bytes(line(event()))
        first = self.collect()
        with self.trace.open("ab") as stream:
            stream.write(line(event(2)))
        self.request["cursors"] = self.cursors(first)
        self.assertEqual(self.events(self.collect()), [event(2)])

    def test_partial_tail_waits_for_newline(self):
        incomplete = line(event(2))[:-1]
        self.trace.write_bytes(line(event()) + incomplete)
        first = self.collect()
        ending = next(x for x in first if x["type"] == "file_end")
        self.assertTrue(ending["partial_tail"])
        self.assertEqual(ending["next_offset"], len(line(event())))
        self.request["cursors"] = self.cursors(first)
        with self.trace.open("ab") as stream:
            stream.write(b"\n")
        self.assertEqual(self.events(self.collect()), [event(2)])

    def test_rotation_keeps_inode_cursor(self):
        self.trace.write_bytes(line(event()))
        first = self.collect()
        with self.trace.open("ab") as stream:
            stream.write(line(event(2)))
        self.trace.rename(self.rotated)
        self.trace.write_bytes(line(event(3)))
        self.request["cursors"] = self.cursors(first)
        self.assertEqual(self.events(self.collect()), [event(2), event(3)])

    def test_invalid_cursor_warns_and_replays(self):
        self.trace.write_bytes(line(event()))
        first = self.collect()
        self.request["cursors"] = {key: 3 for key in self.cursors(first)}
        output = self.collect()
        self.assertIn("cursor_invalid", output[-1]["warnings"])
        self.assertEqual(self.events(output), [event()])

    def test_cursor_beyond_shrunk_file(self):
        self.trace.write_bytes(line(event()) + line(event(2)))
        first = self.collect()
        self.trace.write_bytes(line(event()))
        self.request["cursors"] = self.cursors(first)
        self.assertIn("cursor_invalid", self.collect()[-1]["warnings"])

    def test_unknown_event_fields_rejected_without_contents(self):
        bad = event()
        bad["text"] = "PRIVATE_INPUT_SENTINEL"
        self.trace.write_bytes(line(bad) + line(event(2)))
        output = self.collect()
        self.assertEqual(self.events(output), [event(2)])
        self.assertNotIn("PRIVATE_INPUT_SENTINEL", json.dumps(output))
        self.assertEqual(output[-1]["invalid_records"], 1)
        self.assertIn("invalid_record", output[-1]["warnings"])

    def test_nested_unknown_field_and_wrong_types_rejected(self):
        for mutate in (lambda x: x["before"].update(keycode=42),
                       lambda x: x.update(scan=True),
                       lambda x: x.update(confirmed="private text"),
                       lambda x: x["after"].update(raw=2)):
            value = event()
            mutate(value)
            with self.assertRaises(ValueError):
                reader.validate_event(value)

    def test_dispatch_enums(self):
        for key, value in (("primary", "raw payload"), ("tap", "arbitrary"),
                           ("committed", 1)):
            candidate = event(kind="dispatch")
            candidate[key] = value
            with self.assertRaises(ValueError):
                reader.validate_event(candidate)

    def test_identity_mismatch_before_opening_trace(self):
        self.trace.symlink_to(self.profile)
        self.request["expected_hostname"] = "wrong-host"
        with self.assertRaisesRegex(reader.ReaderError, "identity_mismatch"):
            self.collect()
        self.request["expected_hostname"] = "fixture-keyboard"
        self.request["expected_profile"] = "wrong-profile"
        with self.assertRaisesRegex(reader.ReaderError, "identity_mismatch"):
            self.collect()

    def test_symlink_not_followed(self):
        self.trace.symlink_to(self.profile)
        output = self.collect()
        self.assertEqual(self.events(output), [])
        self.assertIn("trace_unreadable", output[-1]["warnings"])

    def test_overlong_record_bounded_and_next_valid_survives(self):
        self.trace.write_bytes(b"x" * (reader.MAX_LINE_BYTES + 4) + b"\n" + line(event()))
        output = self.collect()
        self.assertEqual(self.events(output), [event()])
        self.assertEqual(output[-1]["invalid_records"], 1)

    def test_oversized_file_not_read(self):
        with self.trace.open("wb") as stream:
            stream.truncate(reader.MAX_FILE_BYTES + 1)
        output = self.collect()
        self.assertEqual(self.events(output), [])
        self.assertIn("trace_oversize", output[-1]["warnings"])

    def test_boot_change_rejects_export(self):
        self.trace.write_bytes(line(event()))
        output = []
        def emit(value):
            output.append(value)
            if value["type"] == "header":
                self.boot.write_text("00000000-0000-0000-0000-000000000002\n")
        with self.assertRaisesRegex(reader.ReaderError, "identity_changed"):
            reader.export(self.request, source=self.source, emit=emit)
        self.assertNotIn("end", [x["type"] for x in output])

    def test_source_wall_clock_regression_does_not_drop_records(self):
        older_clock = event(2)
        older_clock["realtime_us"] = 1
        self.trace.write_bytes(line(event()) + line(older_clock))
        self.assertEqual(self.events(self.collect()), [event(), older_clock])

    def test_missing_files_warn(self):
        output = self.collect()
        self.assertIn("trace_missing", output[-1]["warnings"])
        self.assertEqual(self.events(output), [])


    def test_rotation_during_open_is_flagged(self):
        self.rotated.write_bytes(line(event(1)))
        self.trace.write_bytes(line(event(2)))
        original_open = self.source.open_trace
        def rotate_after_first_open(path):
            fd = original_open(path)
            if path == self.rotated:
                self.trace.replace(self.rotated)
                self.trace.write_bytes(line(event(3)))
            return fd
        self.source.open_trace = rotate_after_first_open
        output = self.collect()
        self.assertEqual(self.events(output), [event(1), event(3)])
        self.assertIn("trace_inventory_changed", output[-1]["warnings"])

    def test_duplicate_inode_is_not_emitted_twice(self):
        self.trace.write_bytes(line(event()))
        os.link(self.trace, self.rotated)
        output = self.collect()
        self.assertEqual(self.events(output), [event()])
        self.assertIn("trace_inventory_changed", output[-1]["warnings"])

    def test_same_boot_daemon_restart_keeps_inode_cursor(self):
        self.trace.write_bytes(line(event(100)))
        first = self.collect()
        self.request["cursors"] = self.cursors(first)
        (self.proc / "123/stat").write_text("123 (matrixd worker) S " + "0 " * 18 + "88 0\n")
        restarted = event(1)
        restarted["monotonic_us"] = 3000
        with self.trace.open("ab") as stream:
            stream.write(line(restarted))
        second = self.collect()
        self.assertEqual(self.events(second), [restarted])
        self.assertNotEqual(first[0]["identity"], second[0]["identity"])

    def test_duplicate_json_keys_rejected_without_echo(self):
        raw = line(event()).replace(b'"row":1', b'"row":9,"row":1')
        self.trace.write_bytes(raw)
        output = self.collect()
        self.assertEqual(self.events(output), [])
        self.assertEqual(output[-1]["invalid_records"], 1)

    def test_disabled_and_source_counter_warnings(self):
        self.trace.write_bytes(line(event()))
        self.status_value["diagnostic_trace"].update(enabled=False, queue_dropped=2)
        self.status.write_text(json.dumps(self.status_value))
        warnings = self.collect()[-1]["warnings"]
        self.assertIn("trace_disabled", warnings)
        self.assertIn("source_counter_warning", warnings)

    def test_forged_first_line_does_not_pass_old_inode_cursor(self):
        self.trace.write_bytes(line(event(1)) + line(event(2)))
        first = self.collect()
        self.request["cursors"] = self.cursors(first)
        self.trace.write_bytes(line(event(3)) + line(event(4)))
        second = self.collect()
        self.assertEqual(self.events(second), [event(3), event(4)])
        self.assertNotEqual(set(self.cursors(first)), set(self.cursors(second)))

if __name__ == "__main__":
    unittest.main()
