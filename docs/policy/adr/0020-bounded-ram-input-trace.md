# ADR-0020: matrix診断を上限付きRAM traceへ分離する

- 状態: 採用済み（既存決定の遡及記録。外部hostの定期保存だけ[ADR-0025](0025-host-bounded-structural-trace-archive.md)で一部置換）
- 記録日: 2026-09-07。最終確認日: 2026-09-15
- 決定日: 不明（参照資料の作成・更新日とは区別する）
- 記録対象: 選択肢・入力性能と保存媒体の関係

## 決定

matrix構造eventだけをnonblocking経路で別writerへ渡し、RAM上で各4 MiB・2世代、0600のtraceを循環保存する。trace障害はcounterへ残し、入力を止めない。device上の永続snapshotは明示採取にする。

当初は永続snapshot全体を明示採取に限定した。2026-09-15以降、明示許可された外部hostへの定期保存は
[ADR-0025](0025-host-bounded-structural-trace-archive.md)の対象とする。RAM writer、入力経路、deviceのmicroSD保存方針は本ADRを維持する。

## 理由

低頻度障害の直前を残しつつ、scan時のI/O負荷、microSDへの常時書込み、入力内容の記録を抑えるため。

## 代替案・影響

通常scanからの同期file writeやdevice上の自動永続snapshotをしない。RAM内だけの履歴は再起動で失われ、queue drop時は証跡が不完全になる。
当初の自動永続保存を行わない理由は保持し、外部hostによる回収の利点と制約はADR-0025で扱う。

## 現状と再検討条件

traceとsnapshot helperはsourceへ実装済み。mapped keycode、文字列、HID payload、script、credentialは対象外。今回実機の権限・retention確認はしていない。

診断項目や保存先を増やす時は入力遅延、容量、秘匿情報、欠落検出を再評価する。

## 根拠・関連仕様

- [docs/ops/matrixd-incident-snapshot.md](../../ops/matrixd-incident-snapshot.md)
- [development/tests/test_matrixd_trace.py](../../../development/tests/test_matrixd_trace.py)
