# matrixd Incident Snapshot Runbook

現在の採用判断: [RAM trace](../policy/adr/0020-bounded-ram-input-trace.md)、[外部hostへの定期保存](../policy/adr/0025-host-bounded-structural-trace-archive.md)。

通常使用中のキー重複、固着、欠落を後から調べるための採取手順です。`matrixd`は通常時、
`/run/hidloom/matrixd-trace.jsonl`と`matrixd-trace.1.jsonl`だけへ構造traceを循環保存します。
各fileは4 MiB、合計は最大8 MiBで、root所有・`0600`です。保存先はRAMなのでmicroSDへの
常時writeはなく、再起動すると履歴は消えます。

traceはrealtime/monotonic timestamp、scan sequence、matrix row/col、raw/debounce遷移、
確定P/R、primary/tap送信結果だけを含みます。mapped keycode、文字列、HID payload、script内容、
credentialは記録しません。writer I/Oやqueue overflowはfail-openで、入力経路を停止せず
`/run/hidloom/matrixd-status.json`の`diagnostic_trace` counterへ残します。

## 連絡を受けた直後

deviceを再起動せず、device上に新しいsnapshot fileを作らないSSH read-only採取を先に行います。
`DEVICE`とlocal保存先は毎回実値・fresh pathへ置き換えます。

```bash
stamp=$(date -u +%Y%m%dT%H%M%SZ)
ssh pi@DEVICE 'sudo -n python3 /usr/lib/hidloom/tools/matrixd_diagnostics_snapshot.py --duration 30 --since "30 minutes ago" --output -' > "matrixd-incident-${stamp}.md"
chmod 600 "matrixd-incident-${stamp}.md"
```

remote側ではroot-only trace/status/journalを読み、既存socketへread-only接続して30秒captureします。
reportはSSH標準出力だけへ流れ、保存はlocal側のfresh fileです。同じpathへ再送・上書きしません。
採取後、reportの次を確認します。

- `package identity`、`boot ID`、`device_profile.json`が対象deviceと一致する。
- rotated/current traceの`invalid_lines=0`で、時系列がscan/monotonic順になっている。
- `diagnostic_trace.queue_dropped` / `io_errors`、`send_failures`、dispatchの`failed`有無。
- matrixd、logicd-core、hidd、outputd status、failed units、関連journalに再起動や異常がない。
- 症状時刻付近の同一row/colでraw反転、確定P/R、dispatch結果がどう並ぶか。

`KC_SH8`を押せる場合は同じprehistoryを取り込んだ後、既存どおり30秒captureし、
`/mnt/p3/matrixd-diagnostics/`へone-shotで`0600`保存します。device上の自動永続snapshotは、誤検知ごとの
microSD writeとscan時負荷を避けるため行いません。

## 外部hostへの定期回収

症状に気づくまでRAM内の履歴が保たない場合は、明示許可された外部hostで
`development/tools/matrixd_trace_archive.py`を1分ごとに実行する。device上の既存traceをSSHで読むだけで、
入力service、trace writer、package、profile、deviceの保存先は変更しない。
専用のsystem timerから`User=`で指定した通常ユーザーとしてcollectorを実行し、既存の許可済みSSH接続と
root-only traceの読取権限を使う。ログアウト後の実行をuser sessionへ依存させず、Codexの定期taskも使わない。
SSH credentialを設定JSONへ書かず、host-localの既存credential管理に従う。

設定JSONの例（接続先・期待値・絶対保存先は実値に置換し、repository外で`0600`保存する）:

```json
{
  "ssh_target": "operator@DEVICE",
  "expected_hostname": "EXPECTED_DEVICE_HOSTNAME",
  "expected_profile": "EXPECTED_DEVICE_PROFILE",
  "archive_root": "/private/host/matrixd-trace-archive",
  "retention_seconds": 604800,
  "max_bytes": 1073741824
}
```

```bash
python3 development/tools/matrixd_trace_archive.py collect --config /private/host/config.json
python3 development/tools/matrixd_trace_archive.py status --config /private/host/config.json
```

まず単発回収と`status`で対象一致、収集成功、private権限、保存容量を確認してから、専用のhost側timerを開始する。
同じcollectorの重複起動を避け、停止時はそのtimerを無効化する。deviceのservice操作は不要。

- 保存物は構造traceの圧縮差分（`.jsonl.gz`）と回収metadata。回収時刻はhostの時計で保持期間を判定し、
  eventのrealtime/monotonic時刻とboot IDを症状の時刻に照合する。deviceの時計が補正された区間は
  realtimeだけで順序や期間を判定しない。入力文字そのものは再現できない。
- 既定は最大7日・1 GiB。管理対象全体と次の転送に必要な余裕を含めて制限し、古い管理対象から削除する。
  入力量により7日未満で消える。期限切れ削除はcollector実行時に行うため、hostやtimerの停止中も
  7日で消える保証はない。保存を終了する時は残存fileの保持・削除方法を確認する。管理対象外の任意fileを削除しない。
- 初回はRAMに残る既存履歴を回収する。以後はboot・file世代・読取位置から差分を取得する。
  接続断、回収失敗、RAMの世代消失、部分行、schema不一致を成功した連続履歴として扱わない。
- 再起動前に未回収だった履歴は消える。回収hostの停止・network切断中に2世代が循環すると遡れないため、
  `status`の最終成功時刻と欠落・errorを確認する。RAM writer側のdrop/errorも別に確認する。
- Buildrootはimageごとのtrace有効化、Python等の読取runtime、SSH・権限の互換確認が必要。
  collectorをapplianceへ搭載せず、通常版での回収成功からBuildroot対応を推定しない。

再発に気づいた時は、おおよその発生日時・timezoneと症状を控え、`status`を確認して対象時刻の保存chunkを調べる。
必要なら上記one-shot snapshotで現在のstatus/journalを追加する。定期回収は構造traceの保存であり、
過去の全daemon状態やhost側IMEの状態が揃うことを保証しない。

## 合否と次の切り分け

- trace上で余分な確定P/Rがある: matrix raw/debounce側を時刻・row/colで切り分ける。
- 確定P/Rは1組だがprimary送信が失敗/再試行: socket owner、service restart、counter、journalを調べる。
- matrix traceは正常だが最終出力だけ重複/欠落: logicd-core、hidd、outputd側のstatus/journalへ進む。
- `queue_dropped`または`io_errors`が増えている: trace欠落を明記し、その区間を完全証拠として扱わない。

採取自体はservice restart、profile apply、package変更、output target変更を行いません。実機更新や
rollbackは別途承認されたpackage/profile手順に従います。
