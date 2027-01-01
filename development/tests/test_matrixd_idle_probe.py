#!/usr/bin/env python3
"""Run the production scan loop with simulated GPIO registers and a virtual clock."""
import json
import random
import socket
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "daemon" / "matrixd"

# Emulate an ideal diode between a switch's column and its driven-low row.
# The GPIO register block is replaced, so this test never opens /dev/gpiomem.
MOCK = r"""
#include <assert.h>
static uint32_t registers[GPIO_MAP_SIZE / 4];
static int64_t tick = 1000000;
static int64_t stop_at;
static int groups, rows_seen, first, ncontacts;
static unsigned pins[10];
static struct contact { int row, col; long long down, up; } contacts[4096];

static int gpio_open(void)
{
    g_gpio = registers;
    return 0;
}
static void gpio_close(void) { g_gpio = NULL; }
static void load_fixture(const Config *cfg)
{
    for (int i = 0; i < 10; ++i)
        pins[i] = cfg->row_gpios[i];
    int r, c;
    long long down, up;
    while (scanf("%d%d%lld%lld", &r, &c, &down, &up) == 4) {
        assert(ncontacts < 4096 && r != c && down < up);
        contacts[ncontacts++] = (struct contact){r, c, tick + down, tick + up};
        if (tick + up + 50000 > stop_at)
            stop_at = tick + up + 50000;
    }
    assert(ncontacts);
}
static int fake_clock(clockid_t id, struct timespec *ts)
{
    (void)id;
    ts->tv_sec = tick / 1000000;
    ts->tv_nsec = (tick % 1000000) * 1000;
    return 0;
}
static void advance_scan(unsigned delay)
{
    tick += delay;
    uint32_t low = 0;
    for (int i = 0; i < 10; ++i) {
        int pin = pins[i];
        int mode = (registers[pin / 10] >> ((pin % 10) * 3)) & 7;
        assert(mode == 0 || mode == 1);
        if (mode == 1)
            low |= 1u << pin;
    }
    assert(registers[REG_GPSET0] == 0);
    if (low) {
        assert(delay == 20);
        if (__builtin_popcount(low) == 4) ++groups;
        else { assert(__builtin_popcount(low) == 1); ++rows_seen; }
    }
    registers[REG_GPLEV0] = ~low;
    while (first < ncontacts && contacts[first].up <= tick) ++first;
    for (int i = first; i < ncontacts && contacts[i].down <= tick; ++i) {
        struct contact k = contacts[i];
        if (k.up > tick && (low & (1u << pins[k.row])))
            registers[REG_GPLEV0] &= ~(1u << pins[k.col]);
    }
    if (tick >= stop_at && !low) g_running = 0;
}
#define usleep(us) advance_scan(us)
#define clock_gettime fake_clock
"""


def replace_once(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)


def compile_fixture(tmp):
    src = (SRC / "matrixd.c").read_text(encoding="utf-8")
    src = src[:src.index("static int gpio_open(void)")] + MOCK + src[src.index("static void gpio_input(int gpio)"):]
    src = replace_once(src, "gpio_init_all(&cfg);", "load_fixture(&cfg); gpio_init_all(&cfg);")
    src = replace_once(src, "gpio_cleanup(&cfg);",
                       'printf("%d %d\\n", groups, rows_seen); gpio_cleanup(&cfg);')
    assert 'open("/dev/gpiomem"' not in src
    (tmp / "fixture.c").write_text(src, encoding="utf-8")
    subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                    "-I", str(SRC), str(tmp / "fixture.c"), str(SRC / "debounce.c"),
                    str(SRC / "trace.c"), "-o", str(tmp / "fixture")], check=True)


def run(tmp, contacts, *, enabled=True, expected_groups=True, override=None, early=False):
    config = json.loads((ROOT / "config/defaults/matrixd.json").read_text(encoding="utf-8"))
    config["scan"]["idle_probe_five"] = enabled
    if early:
        # The pinned early config omits matrix_type and disables the tap.
        config["matrix"].pop("matrix_type")
    if override:
        config["scan"].update(override)
    path = tmp / "sink"
    config["ipc"] = {"socket_path": str(path), "tap_socket_path": "" if early else "none"}
    (tmp / "config.json").write_text(json.dumps(config), encoding="utf-8")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sink:
        sink.bind(str(path))
        sink.listen(1)
        sink.settimeout(5)
        with subprocess.Popen([str(tmp / "fixture"), str(tmp / "config.json")],
                              env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                proc.stdin.write("".join("%d %d %d %d\n" % k for k in sorted(contacts, key=lambda k: k[2])).encode())
                proc.stdin.close()
                data = bytearray()
                with sink.accept()[0] as conn:
                    conn.settimeout(5)
                    while block := conn.recv(65536):
                        data.extend(block)
                assert proc.wait(timeout=5) == 0
                groups, rows = map(int, proc.stdout.read().split())
                assert rows and (groups > 0) == expected_groups, (groups, rows)
            finally:
                if proc.poll() is None:
                    proc.kill()
        path.unlink()
    assert data.startswith(b"\xffSYN\xffEND") and len(data) % 4 == 0
    return [bytes(data[i:i+4]) for i in range(8, len(data), 4)]


def packet(key, action):
    return f"{action}{key[0]}{key[1]}\n".encode()


def main():
    with tempfile.TemporaryDirectory(prefix="scan5-") as temp:
        tmp = Path(temp)
        compile_fixture(tmp)
        keys = [(r, c) for r in range(10) for c in range(10) if r != c]
        for gap in (160000, 550000):
            contacts = []
            expected = []
            t = gap
            for key in keys:
                contacts.append((*key, t, t + 18000))
                expected.extend(packet(key, x) for x in "PR")
                t += gap + 18000
            assert run(tmp, contacts) == expected

        assert run(tmp, contacts, early=True) == expected

        # Sweep the scan phase without relying on the host scheduler.
        # Cover 9 ms at the deep-idle boundary and 10 ms in both modes.
        for gap, width in ((135000, 10000), (525000, 10000), (525000, 9000)):
            rng = random.Random(20261230)
            contacts = []
            t = gap
            for key in keys * 6:
                t += rng.randrange(20000)
                contacts.append((*key, t, t + width))
                t += gap + width
            assert run(tmp, contacts) == [packet(k, x) for k in keys * 6 for x in "PR"]

        # Simultaneous opposite paths, both release orders, a short glitch and
        # a quick re-press. A group hint must never become a reported position.
        a, b = (0, 1), (1, 0)
        for first, second in [(a, b), (b, a)]:
            contacts = [(*a, 550000, 552000), (*a, 1120000, 1160000),
                        (*b, 1120000, 1160000)]
            contacts[1 if first == a else 2] = (*first, 1120000, 1140000)
            contacts.append((*second, 1175000, 1195000))
            expected = [packet(a, "P"), packet(b, "P"), packet(first, "R"),
                        packet(second, "R"), packet(second, "P"), packet(second, "R")]
            assert run(tmp, contacts) == expected
            assert run(tmp, contacts, enabled=False, expected_groups=False) == expected

        # Holding one key past the deep-idle threshold keeps the normal scan.
        # An overlapping second key must still be seen and released first.
        held = [(*a, 20000, 720000), (*b, 630000, 648000)]
        assert run(tmp, held, expected_groups=False) == [
            packet(a, "P"), packet(b, "P"), packet(b, "R"), packet(a, "R")]

        for override in ({"debounce_mode": "count"}, {"reapply_pull_each_scan": True},
                         {"idle_after_ms": 0, "deep_idle_after_ms": 0}):
            assert run(tmp, [(*a, 560000, 600000)], expected_groups=False,
                       override=override) == [packet(a, "P"), packet(a, "R")]
    print("ok: 90 directed contacts in both idle modes, overlap, bounce, re-press and fallback")


if __name__ == "__main__":
    main()
