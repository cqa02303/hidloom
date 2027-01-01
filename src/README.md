# キーボードの実装

通常のUSB入力は [matrixd](daemon/matrixd/README.md) が接点を読み取り、
[logicd-core](native/hidloom_logicd_core/) がキーを解釈します。
[outputd](native/hidloom_outputd/) が出力先を選び、[hidd](native/hidloom_hidd/) がPCへ送ります。
Bluetoothや本体への出力、マクロ処理の分岐は[構成図](../docs/architecture/system-overview.md)を参照してください。

| フォルダ | 内容 |
|---|---|
| [`daemon/`](daemon/README.md) | Cのキー走査、Pythonの制御・表示・通信、Web UI、共通モジュール |
| [`native/`](native/) | Rustの入力処理と出力サービス、CのUSB初期化と入力用コマンド |
| [`macro/`](macro/README.md) | マクロの書式、キー送信、使用例 |
| [`scripts/`](scripts/README.md) | サービスや導入処理が使う補助スクリプト |

設定は [`config/`](../config/README.md)、テストは [`development/tests/`](../development/tests/README.md) にあります。
