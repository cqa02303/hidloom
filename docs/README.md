# HIDloom ドキュメント

| 目的 | 参照先 |
|---|---|
| 使い始める（Guides） | [導入方法を選ぶ](ops/install/INSTALL.md) ・ [Raspberry Pi OSを準備する](ops/install/FRESH_INSTALL.md) ・ [キー割り当てを確認する](keycode/GETKEYMAP.md) |
| 動作を確認する（Specifications） | [全体仕様](architecture/specification.md) ・ [サービス別の仕様](daemon/specs/README.md) ・ [キーコードの互換性](keycode/README.md) ・ [配線と基板](hardware/README.md) |
| 実装をたどる（Architecture） | [構成図と入力経路](architecture/system-overview.md) ・ [モジュールの分担](architecture/module-structure.md) ・ [設計判断の記録](policy/adr/README.md) |
| 更新・復旧する（Operations） | [パッケージ作成と配布](ops/release-packaging-runbook.md) ・ [早期起動の更新](ops/rpi-os-early-initramfs-experiment.md#早期起動パッケージの更新) ・ [障害の調査と復旧](ops/failure-patterns.md) |

分野ごとの資料は[分類別入口](#分類別入口)から、コードや設定ファイルは[リポジトリの構成](../README.md#リポジトリの構成)からたどれます。

## まず見る入口

| 目的 | ファイル |
|---|---|
| プロジェクト概要と導入 | [../README.md](../README.md) |
| Raspberry Pi OS package / Buildroot image の選択 | [ops/install/INSTALL.md](ops/install/INSTALL.md) |
| Raspberry Pi Zero 2 W keyboard package / M6 image の導入 | [hardware/raspberry-pi-zero-2-w-keyboard-release.md](hardware/raspberry-pi-zero-2-w-keyboard-release.md) |
| Raspberry Pi 4 touch panel package の導入 | [hardware/raspberry-pi-4-touch-panel-package.md](hardware/raspberry-pi-4-touch-panel-package.md) |
| 現在の決定、理由、他案・関連制約 | [policy/adr/README.md](policy/adr/README.md) |
| 実機失敗パターンの検出、復旧、回帰確認 | [ops/failure-patterns.md](ops/failure-patterns.md) |
| release bundle / Debian package の build、deploy、verify、rollback | [ops/release-packaging-runbook.md](ops/release-packaging-runbook.md) |
| PID待ちと開発を分離するrelease channel / RC昇格方針 | [ops/release-channel-policy.md](ops/release-channel-policy.md) |
| daemon ごとの詳細仕様、実装時に守る条件、移植時 checklist | [daemon/specs/README.md](daemon/specs/README.md) |
| Zero / Zero 2 向け runtime profile 方針 | [../config/profiles/README.md](../config/profiles/README.md) |
| テストと helper の棚卸し | [ops/test-script-inventory.md](ops/test-script-inventory.md) |
| Buildroot / fast boot 実験計画 | [ops/buildroot-fast-boot-experiment.md](ops/buildroot-fast-boot-experiment.md) |
| Raspberry Pi OS early-initramfs 実験 | [ops/rpi-os-early-initramfs-experiment.md](ops/rpi-os-early-initramfs-experiment.md) |
| daemon とデータフローの全体像 | [architecture/system-overview.md](architecture/system-overview.md) / [architecture/system-overview.svg](architecture/system-overview.svg) |

完了済みロードマップや古い進捗ログはprivate workspaceのarchiveへ移し、public exportには同期しません。

## root の役割

開発用の `docs/` 直下に置くMarkdownは、次の5文書に限定します。
public exportでは内部進捗4文書を除外し、`README.md`だけを同期します。

| ファイル | 内容 |
|---|---|
| [README.md](README.md) | `docs/` 全体の索引 |

root に残す理由と新規文書の配置ルールは [policy/documentation-policy.md](policy/documentation-policy.md) を参照してください。

## 分類別入口

個別文書の網羅一覧は、各カテゴリの `README.md` に置きます。
`docs/README.md` は入口と分類表に留めます。

| 分類 | 入口 |
|---|---|
| 全体仕様・アーキテクチャ | [architecture/README.md](architecture/README.md) |
| 方針・決定事項 | [policy/README.md](policy/README.md) |
| daemon / IPC | [daemon/README.md](daemon/README.md) |
| Bluetooth / BLE | [bluetooth/README.md](bluetooth/README.md) |
| connectivity / host identity | [connectivity/README.md](connectivity/README.md) |
| feature design | [feature/README.md](feature/README.md) |
| image gallery | [gallery/README.md](gallery/README.md) |
| hardware / board / matrix | [hardware/README.md](hardware/README.md) |
| HID extension | [hid/README.md](hid/README.md) |
| input / IME | [input/README.md](input/README.md) |
| interaction UI | [interaction/README.md](interaction/README.md) |
| keycode compatibility | [keycode/README.md](keycode/README.md) |
| lighting / LED / OLED | [lighting/README.md](lighting/README.md) |
| macro | [macro/README.md](macro/README.md) |
| manual pages | [man/README.md](man/README.md) |
| MIDI / audio | [midi/README.md](midi/README.md) |
| Morse | [morse/README.md](morse/README.md) |
| ops / verification | [ops/README.md](ops/README.md) |
| research | [research/README.md](research/README.md) |
| Vial / VIL | [vial/README.md](vial/README.md) |

## 外部 daemon README

daemon 固有の利用説明は各 daemon directory の README に残します。

| daemon | README |
|---|---|
| matrixd | [../src/daemon/matrixd/README.md](../src/daemon/matrixd/README.md) |
| logicd | [../src/daemon/logicd/README.md](../src/daemon/logicd/README.md) |
| usbd | [../src/daemon/usbd/README.md](../src/daemon/usbd/README.md) |
| viald | [../src/daemon/viald/README.md](../src/daemon/viald/README.md) |
| httpd | [../src/daemon/http/README.md](../src/daemon/http/README.md) |
| i2cd | [../src/daemon/i2cd/README.md](../src/daemon/i2cd/README.md) |
| ledd | [../src/daemon/ledd/README.md](../src/daemon/ledd/README.md) |
| btd | [../src/daemon/btd/README.md](../src/daemon/btd/README.md) |
| spid | [../src/daemon/spid/README.md](../src/daemon/spid/README.md) |
| sessiond | [../src/daemon/sessiond/README.md](../src/daemon/sessiond/README.md) |
