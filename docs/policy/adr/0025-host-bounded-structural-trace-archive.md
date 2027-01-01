# ADR-0025: 明示許可された外部hostで構造traceを上限付き保存する

- 状態: 採用済み（設計採用。個別hostの配置・稼働確認とは区別する）
- 決定日・記録日・最終確認日: 2026-09-15
- 適用範囲: 低頻度の入力異常を後から調べる、明示許可された外部hostの定期回収
- 置換範囲: [ADR-0020](0020-bounded-ram-input-trace.md)の永続保存を明示採取に限定する条項のうち外部hostへの保存だけ。deviceのRAM trace、nonblocking writer、microSD保存方針は維持する。

## 決定

外部hostの通常ユーザーがSSHで既存RAM traceを読み、構造fieldのallowlistを検証して、専用のprivate領域へ圧縮差分を保存する。対象hostname/profileを確認し、boot・file世代・読取位置を追跡する。保持期間と管理対象の総容量を制限し、古い管理対象だけを自動削除する。配置、対象、保存期間・容量、停止方法を個別に承認された範囲で設定する。

入力文字、mapped keycode、HID payload、script内容、credentialは収集しない。deviceのtrace容量拡大、service再起動、入力送信、設定・package変更は回収の前提にしない。保存先・接続先・credential運用・個別証跡はhost-localに置く。

## 理由

RAMの循環範囲を過ぎてから症状に気づくと、調べたい直前の履歴が失われる。外部hostで差分を回収すれば、deviceのRAM容量とmicroSDへの常時書込みを増やさず、気づいてから確認するまでの時間を延ばせる。

## 代替案・影響

- RAM容量拡大はdeviceのmemoryを消費し、再起動による消失も防げない。
- device上の自動snapshotはmicroSDへの常時書込みを増やすため採用しない。
- 外部回収にはnetwork・SSH・hostの稼働が必要で、接続断中の循環や回収直前の再起動は欠落になり得る。回収失敗・世代変更・欠落を記録し、連続性を保証できない区間を完全な証跡と扱わない。
- 構造traceも打鍵時刻とmatrix座標を含む診断情報である。保存先をprivateに保ち、保持上限と停止・期限切れ処理を運用する。

## 現状と再検討条件

実装・設定・確認手順は[既存runbook](../../ops/matrixd-incident-snapshot.md#外部hostへの定期回収)を入口とする。採用は個別hostでの導入成功や入力異常の原因判明を意味しない。

collectorは外部host用であり、Buildroot applianceへ常駐追加しない。Buildrootからの回収は対象imageのtrace有効化・読取runtime・権限の互換確認を要し、通常版での成功をそのまま適用しない。

入力遅延、回収負荷、長い欠落、容量上限、保存情報の追加が問題になった場合に再検討する。ログに余分な確定P/Rがあるだけで回路不良と断定せず、raw/debounceと後段処理の境界を調べる。

## 根拠・関連仕様

- [RAM traceの決定](0020-bounded-ram-input-trace.md)
- [採取・切り分け手順](../../ops/matrixd-incident-snapshot.md)
- [外部host collector](../../../development/tools/matrixd_trace_archive.py)・[read-only reader](../../../development/tools/matrixd_trace_archive_reader.py)
