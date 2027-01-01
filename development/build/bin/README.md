# 実行ファイルの配置

開発時の出力先は `development/artifacts/bin/` です。配布パッケージでは従来の `bin/` に実行ファイルを配置します。

現在は `src/native/hidloom_send/build.sh` と `src/native/hidloom_hidd/build.sh` が以下を生成します。

- `development/artifacts/bin/hidloom-key`
- `development/artifacts/bin/hidloom-keytext`
- `development/artifacts/bin/hidloom-oled`
- `development/artifacts/bin/hidloom-notify`
- `development/artifacts/bin/hidloom-ctrl`
- `development/artifacts/bin/hidloom-hidd`

生成物は git 管理外です。ソースは `src/native/hidloom_send/` と `src/native/hidloom_hidd/` にあります。
各build wrapperはhard cut前の旧名binaryを`development/artifacts/bin/`とcross-build出力から除去してからcanonical名をinstallします。
手動監査と安全な除去は`python3 development/tools/generated_binary_hygiene.py [--clean]`で実行できます。

KC_SHn script の実行時は、`logicd` が実行ファイルのディレクトリを `PATH` の先頭に追加します。
script からはパスの指定なしで `hidloom-notify` や `hidloom-ctrl` を呼べます。

`hidloom-hidd` は systemd unit から呼ぶ native HID report broker です。Python `usbd` と
同じ broker socket を使うため、通常は `hidloom-hidd.service` 経由で owner を切り替えます。
