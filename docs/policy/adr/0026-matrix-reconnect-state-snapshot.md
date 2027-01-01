# ADR-0026: matrixd再接続時に押下状態snapshotを同期する

- 状態: 採用済み（ローカル実装・mock検証済み。実機未確認）
- 決定日・記録日: 2026-12-01
- 最終確認日: 2026-12-05（M6搭載判断と検証境界を補足）
- 記録対象: matrixdとlogicd-core-rs間の再接続、4-byte packet互換、source 0の状態復旧
- 関連する決定: [ADR-0001](0001-native-input-core.md)のnative input ownerと[ADR-0024](0024-native-owner-transactions.md)のsource寿命を維持する。

## 決定

`matrixd` は接続中のUnix socketのEOFをscanごとに確認し、切断を検知したら再接続する。再接続後にscanを再開し、debounceで確定したP/R eventを時系列で送ってから、押下中の座標を押下順で並べた4-byte block snapshotを送る。通常のP/R packet形式は変更しない。

`logicd-core-rs` はsnapshotをsource 0の状態置換として処理し、差分を一括反映して最終HID reportを出す。既存のnative keyとmomentary layerは状態から復元する。新規snapshotからdelegated action、toggle、default-layer、one-shot actionを実行しない。snapshotに含まれない古いdelegated keyはdelegate event queueから解放する。

snapshot framingは4-byte blockを使う。開始は`FF 53 59 4E`、座標は`FF row col 00`、終了は`FF 45 4E 44`である。旧clientは予約blockを無視し、後続のP/R eventを従来どおり受け取れる。

## 理由

matrixdは押下状態が変わるまでpeer EOFを検知せず、logicd-core-rsが再起動して押下状態を失っても、押下を保ったキーを再送しない。再接続時の個別P送信だけでは古いkeyの解放と複数keyの差し替えを一括できず、delegated actionの再実行や一時的なall-up reportを起こし得る。

4-byte block framingなら既存の`readexactly(4)` clientとのpacket境界を保てる。同じmatrix stream上で再接続後に観測したイベントを先に届け、snapshotで最終状態を照合するため、イベントをsnapshot後に重ねて一時解放や再押下を作らず、別control socketとの順序競合も避けられる。

## 代替案・影響

- write失敗時だけ再接続する案では、キー変化が無い切断を検知できない。
- 再接続時に押下中のPだけを個別送信すると、状態が残るcoreでは重複になる。core再起動時はdelegated side effectを再実行する可能性があり、古い押下の解放も表現できない。
- EOF時にsource 0全体を解放すると、新旧接続のEOF処理順で新接続の入力を解放し得る。既存のlegacy matrix接続寿命も変わる。
- 旧Python logicdとM3 routerはsnapshot blockを無視するため、P/R event互換は保つがsnapshotによる復旧は行わない。
- core再起動時に押されたままのdelegated actionと非momentary layer actionは再実行しない。解除後の次の押下で通常処理へ戻る。
- matrixdはsocket未接続中にscanを止めて接続を再試行する。その間に押して離したkeyは観測されず、再接続時点でheldでない短いtapは再生しない。

## Buildroot M6への搭載

[ADR-0015](0015-buildroot-appliance-boundary.md)に従い、snapshot同期を現行M6にも搭載する。offline keyboardでもnative coreの再起動後に押下状態を照合する必要があり、Raspberry Pi OSと同じmatrix stream契約を保つためである。旧M3 routerの互換動作は、M6での採否を表さない。

| 評価対象 | M6での判断と根拠 |
| --- | --- |
| 搭載経路・保守性 | `hidloom_m6_defconfig`は`HIDLOOM_MATRIXD`を有効にし、local sourceの`src/daemon/matrixd`をbuildする。native build helperは同じ`hidloom_logicd_core` crateをARMv7へbuildし、`post-build-m6.sh`が配置する。M6専用forkやschema移行は追加しない |
| 依存 | 既存libc/POSIX APIとRust crate内の処理であり、Buildroot package、Cargo依存、Python moduleの追加はない。defconfigとstagingの追加変更は不要 |
| network露出 | 既存のlocal Unix socket上で同期する。listener、port、HTTP、Wi-Fi、Bluetoothの追加はなく、M6のoffline境界を維持する |
| RAM | `MAX_ROWS=16`、`MAX_COLS=16`で、`press_order`は2048 bytesの固定配列。保留eventは4096個、一時snapshotは256個の固定上限で、配置量はそれぞれ`4096 * sizeof(MatrixdDeferredEvent)`と`256 * sizeof(MatrixdSnapshotKey)`である。coreの1 snapshotも256座標を上限とする。対象ABIのpadding、総stack使用量、allocator込みRSSは未測定 |
| 起動・入力遅延 | init順序やserviceは変えない。初回接続も安定したdebounce状態を待って同期し、scanごとにtimeout 0のpeer pollを追加する。起動marker、scan負荷、再接続後の入力遅延は未測定であり、起動時間不変とは判定しない |
| binary・image容量 | 共有C/Rust sourceへ処理と状態を追加する。rootfs package構成と設定seedの形式は維持する。ARMv7 binaryとimageの増分sizeは未測定 |

M6搭載の採用と、新sourceのimage生成・検証完了は分ける。hostでのmatrixd reconnect mockとcore socket fixtureは共有sourceの契約を確認するが、M6のARMv7 binary、rootfsへの収録、実機GPIO/HID deliveryを証明しない。Debian packageのbuild・検証をM6 imageの合格証跡として流用しない。新sourceのM6候補は未検証のまま残す。

次にM6 imageを生成する際は、[M6 build入口](../../../development/build/buildroot/README.md#m6-reproducible-build)から同じsourceのC/Rust binaryを再buildし、artifact verifier、ARM import/runtime smokeを通す。既存runtime smokeはsnapshot再接続を直接試験しないため、ARMv7での再接続・押下状態照合も別に確認する。実機では初回入力と再接続後のheld/release、key/modifier非固着、`hidg ready`、USB enumerate、`matrixd ready`、`logicd ready`、`input-to-HID ready`、`usable keyboard`を記録する。

## 現状と再検討条件

Rust unit test、logicd-core socket fixture、instrumented matrixdと仮Unix socketによるmockで確認した。実機のdaemon再起動、GPIO入力、HID report deliveryはこの記録では確認していない。実機確認はservice restartやdeployの許可を得た別作業で行う。

旧Python receiverでの切断復旧が必要になった場合、delegated actionを再実行しない契約を保った上でsnapshot対応を追加する。matrixdのscan間隔やdebounce待ちが再接続後の入力遅延を超える測定が出た場合も再検討する。

## 根拠・関連仕様

- [matrixd実装](../../../src/daemon/matrixd/matrixd.c)・[matrixd reconnect mock](../../../development/tests/test_matrixd_reconnect.py)
- [logicd-core実装](../../../src/native/hidloom_logicd_core/src/main.rs)・[delegate transaction](../../../src/native/hidloom_logicd_core/src/delegate.rs)・[core socket fixture](../../../development/tests/test_logicd_core_rs_tool.py)
- [matrixd運用条件](../../daemon/specs/matrixd/runtime-priority-ideal.md)・[logicd-core仕様](../../daemon/specs/logicd-core-rs/README.md)
- [M6 defconfig](../../../development/build/buildroot/hidloom-external/configs/hidloom_m6_defconfig)・[matrixd Buildroot package](../../../development/build/buildroot/hidloom-external/package/hidloom-matrixd/hidloom-matrixd.mk)
- [M6 native build](../../../development/tools/buildroot_m4_native_build.sh)・[M6 staging](../../../development/build/buildroot/hidloom-external/board/hidloom/post-build-m6.sh)・[M6 runtime smoke](../../../development/tools/buildroot_m6_runtime_smoke.py)
