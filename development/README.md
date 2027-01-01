# 開発と配布

| フォルダ | 内容 |
|---|---|
| [`build/`](build/README.md) | Buildroot、生成済み基板データ、ビルド出力の案内 |
| [`packaging/`](packaging/README.md) | Debianパッケージと配布物の作成、更新、検証 |
| [`install/`](install/) | Raspberry Pi OSの初期設定とUSB機器の設定 |
| [`tests/`](tests/README.md) | 自動テスト、CI、実機での検証 |
| [`tools/`](tools/README.md) | 操作、測定、診断、MCPサーバー、公開前の監査 |
| [`generators/`](generators/) | KiCad、Vial、Windows用データの生成 |

ソースからのビルドは[再現手順](../docs/ops/public-source-rebuild-runbook.md)、
検証は[開発・貢献手順](../.github/CONTRIBUTING.md)を参照してください。
作業中に生成した実行ファイルや測定結果は `development/artifacts/` に保存し、Gitの管理対象から外します。
