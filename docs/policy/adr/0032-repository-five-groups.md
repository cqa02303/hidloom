# ADR-0032 リポジトリ直下を5つの用途に分ける

- 状態 採用済み
- 決定日・記録日・最終確認日 2027-01-01
- 適用範囲 ソース管理、ビルド、テスト、配布、ドキュメント
- 置換対象 [ADR-0030](0030-repository-root-layout.md)

## 決定と理由

[リポジトリ直下](../../../README.md#リポジトリの構成)の文書、実装、設定、ハードウェア、開発用ファイルを
`docs/`、`src/`、`config/`、`hardware/`、`development/` に分ける。入力処理の実装が
補助ツールに混在し、テストやビルド、配布手順の入口が複数の場所に分かれていたためである。
文書のURLを維持するため、`docs/` 内の分類を保ち、[索引](../../README.md)に目的別の入口を置く。

## 旧配置からの移行

| 旧パス | 新パス |
|---|---|
| `daemon/`、`macro/`、`script/` | `src/daemon/`、`src/macro/`、`src/scripts/` |
| `tools/` 内のRustとCの実装 | `src/native/` |
| `config/default/`、`config/` 直下のJSON | `config/defaults/`、`config/policies/` |
| `system/systemd/`、`system/windows/` | `config/systemd/`、`config/drivers/windows/` |
| `hardware/kicad/`、`hardware/case/` | `hardware/pcb/`、`hardware/enclosure/` |
| `tools/package/`、`system/install/` | `development/packaging/`、`development/install/` |
| その他の `tools/`、`tests/` | `development/tools/`、`development/tests/` |
| `build/generators/`、`build/artifacts/`、開発用の `bin/` | `development/generators/`、`development/artifacts/`、`development/artifacts/bin/` |
| 開発時の `demo/assets/` | `development/artifacts/demo/assets/` |
| その他の `build/` | `development/build/` |

## 影響と再検討条件

Gitと各ツールが場所を指定する設定、ライセンス、README、Makefile、導入スクリプト2本はルートに残す。
[公開用メタデータ](0029-public-metadata-directory.md)は公開版の `metadata/` に保つ。
[配布パッケージ](../../../development/packaging/README.md)では、既存の起動設定とマクロが参照する
`bin/`、`daemon/matrixd/matrixd`、`build/package-manifest.json`、`demo/assets/` の各パスを維持する。
Raspberry Pi OS と Buildroot のどちらも、この再編に伴う機能追加や常駐プロセスの追加はない。

配布先のディレクトリやサービスの起動方法を変更する場合は、既存設定との互換性と復旧手順を再検討する。
検証方法は[自動テスト](../../../development/tests/README.md)と[公開ソースからの再現手順](../../ops/public-source-rebuild-runbook.md)に従う。
