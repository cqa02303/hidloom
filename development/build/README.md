# ビルドと生成データ

| フォルダ | 内容 |
|---|---|
| [`buildroot/`](buildroot/README.md) | Buildrootでキーボード用イメージを作るための定義と追加ファイル |
| [`generated/`](generated/README.md) | KiCadやVialの定義から生成し、Gitで管理するデータとレポート |
| [`bin/`](bin/README.md) | 実行ファイルのビルドと配置に関する説明 |

生成ツールは [`development/generators/`](../generators/) にあります。ビルドしたパッケージは
`development/build/packages/` に、測定結果や一時生成物は `development/artifacts/` に置きます。
実機で使う設定の既定値は [`config/defaults/`](../../config/defaults/README.md) を参照してください。
