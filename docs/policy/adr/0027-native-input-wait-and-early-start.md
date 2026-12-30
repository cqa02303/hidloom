# ADR-0027: 入力処理の待機と early 起動の並列化

- 決定日・記録日 2026-12-30
- 状態 採用。対象は Raspberry Pi OS の通常経路と early boot、共通の Rust 実装を使う Buildroot M6。

## 決定と理由

logicd-core と outputd は Linux の poll で入力と書き込み可能通知を待つ。
従来の 1 ms ごとの確認は、無入力でも状態ファイルを繰り返し作り直し、入力直前に待機へ入ると転送を遅らせた。
[出力先の責務](0002-output-device-owners.md)と[入力順序と解除の契約](0024-native-owner-transactions.md)を保つため、
各プロセスの既存の処理順と一巡の処理上限を維持する。

outputd はフレーム処理・制御操作・500 ms ごとの接続確認で状態を発行する。
logicd-core は同じ一巡の更新をまとめる。委譲先の応答、予約入力、入力元の有効期限、保留中の送信と
自動解放の確認は待機時間に反映する。既存の LOGICD_CORE_IDLE_POLL_MS は明示時に待機上限として使い、
既定の再送・出力確認間隔は 1 ms とする。hidd は期限が過ぎたら送信判定に戻る。

Raspberry Pi OS の early 起動では実ルートと /dev 移動後に 9 ファイルを一括配置し、
hidd・outputd・logicd-core の初期化を重ねる。matrixd の開始条件は両キーボードの解放、USB 経路、
入力ソケットと 3 プロセスの生存確認である。既存の引き継ぎと通常起動への復帰手順は
[実験手順](../../ops/rpi-os-early-initramfs-experiment.md)を参照する。

## 影響と再検討

M6 は共通 Rust コードに含める。追加の crate・常駐プロセス・ネットワーク接続は 0 件。
Linux の poll ABI を対象とし、Raspberry Pi OS 用起動スクリプトは M6 に含めない。
新しい CPU ABI への移植、入力欠落、解放の遅延、接続状態の更新停止、起動時の引き継ぎ失敗で再検討する。
起動計測では USB 準備、入力準備、Windows の再認識と初回打鍵を区別する。
