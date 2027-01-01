# daemon

Runtime daemon implementations live here. Each daemon owns one process boundary and keeps its detailed usage notes in its own README.

Modules in `shared/` provide repository paths, Vial layout and effect metadata, and script checks for more than one daemon.

## Daemons

| daemon | role |
|---|---|
| [`matrixd`](matrixd/README.md) | GPIO matrix scan daemon |
| [`logicd`](logicd/README.md) | companion control plane for keymap, layer state, macro, status, and advanced actions |
| [`i2cd`](i2cd/README.md) | OLED display and light I2C-side status daemon |
| [`ledd`](ledd/README.md) | serial LED animation and VialRGB daemon |
| [`usbd`](usbd/README.md) | legacy USB HID report broker / rollback daemon |
| [`sessiond`](sessiond/README.md) | PTY terminal mirror and session output policy daemon |
| [`viald`](viald/README.md) | Vial protocol bridge daemon |
| [`http`](http/README.md) | HTTPS Web UI and API daemon |
| [`btd`](btd/README.md) | Bluetooth HID daemon |
| [`spid`](spid/README.md) | SPI pointing-device daemon |

## Related files

- [Native services](../native/) include `hidloom_logicd_core`, `hidloom_outputd`, `hidloom_hidd` and `hidloom_uidd`.
- [Service definitions](../../config/systemd/), [runtime defaults](../../config/defaults/README.md), [board wiring](../../config/boards/) and [runtime profiles](../../config/profiles/README.md) live under `config/`.
