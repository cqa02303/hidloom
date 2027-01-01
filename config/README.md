# 設定ファイル

| フォルダ | 内容 |
|---|---|
| [`defaults/`](defaults/README.md) | キーマップ、表示、接点走査の既定値と初期スクリプト |
| [`boards/`](boards/) | 基板の配線、キー配置、LED位置 |
| [`device-profiles/`](device-profiles/) | 機種ごとに導入する設定ファイルとサービスの選択 |
| [`profiles/`](profiles/README.md) | Raspberry Piの性能や用途に応じた設定の差分 |
| [`systemd/`](systemd/) | Raspberry Pi OSで使うサービスとタイマーの定義 |
| [`drivers/windows/`](drivers/windows/README.md) | Windows用のキーボード配列とドライバーの導入 |
| [`policies/`](policies/) | 配布範囲、USB識別子、依存関係、リポジトリの検査条件 |

[基板別設定](../docs/hardware/board-profiles.md)と[導入手順](../docs/ops/install/INSTALL.md)を参照してください。
Raspberry Pi OSで運用中のキーマップや利用者の設定は実機の `/mnt/p3/` に保存されます。
