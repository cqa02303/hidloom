# matrixd Behavior Contract

## Scan Contract

- stable state が変化したときだけ event を出す。
- raw read が揺れている間は stable transition として確定しない。
- 同一 key の press を release なしに二重発行しない。
- 同一 key の release を press なしに二重発行しない。
- scan interval を変更しても、event ordering は保持する。

## 待機中の5パターン走査

`scan.idle_probe_five` の既定値は `false` である。対象はGPIOが有効な10行10列の
`charlieplex` で、行と列の配列が同じ順序の異なる10本（GPIO 0〜31）を指す場合に限る。
対角を除外し、行はLOW出力、列はプルアップ、押下はLOW、確定は経過時間方式とする。
各走査でのプル再設定、独立スイッチ、独立エンコーダーを使う場合など、条件を満たさない設定では通常走査を続ける。

全解放と初期同期を確認し、起動時のイベント抑止が終わり、待ち時間が通常より長くなった場合に使う。
行番号を1から数えて、`{1,2,3,4}`、`{1,5,6,7}`、`{2,5,8,9}`、`{3,6,8,10}`、`{4,7,9,10}` の各4本をLOWにし、残る6本を読む。
各組で通常の安定待ち時間を守り、検出の有無にかかわらず4本を入力に戻す。
LOWを検出すると次の待機を挟まず通常走査を行う。簡易走査から押下位置や押下時刻を確定しない。
押下中、確定待ち、再接続時の同期中は通常走査を使う。
簡易走査前の待ち時間は、通常の待ち時間に、待機時と通常時の差の半分（μs単位で切り捨て）を加えた値とする。

### 端末ごとの永続設定

通常起動はパッケージ付属の `config/defaults/matrixd.json` を基に
`scan.idle_probe_five` だけを `true` にした設定を `/etc/hidloom/matrixd-scan5.json` に置く。
`matrixd.service` の端末別設定で `ExecStart=` を空にしてから、パッケージの実行ファイルと上記ファイルを指定する。
`/run` の一時設定は撤去し、元のサービスの優先度とイベント出力先を維持する。

早期起動は `--matrixd-config` で渡す設定にも同じ値を指定する。
早期専用のソケットと無効の tap を保ち、通常版と同じソースからイメージを再生成する。
パッケージ更新時は端末別設定と新しい既定値の差分を点検し、GPIOと走査条件が両経路で揃うことを確認する。
取り消す場合は通常サービスの端末別設定を外し、早期起動は無効にするか元の検証済み構成へ戻す。

## Coordinate Contract

- physical row / column は documented matrix map と一致する。
- logical coordinate への変換を変更する場合、keymap 互換性への影響を記録する。
- board profile 追加時は、未定義 pin を暗黙の有効 pin として扱わない。

## Debounce Contract

- debounce threshold 未満の揺れは event にしない。
- threshold 到達後、確定 event は 1 回だけ出す。
- event delivery が失敗した transition を stable committed state として扱わない。
- threshold や sampling rate を変更する場合、実機で missed input と false input の両方を見る。
- scan 高速化では busy loop guard と row settle time を両方確認する。

## Load / Noise Contract

- LED high-brightness effect の負荷で ghost input が再発しないことを確認する。
- RT priority 変更は matrixd 単体 CPU だけで判断せず、key event count、ledd key message、daemon log を合わせて見る。

## Diagnostics

- scan start、hardware init failure、profile mismatch はログに残す。
- latency instrumentation を追加する場合、通常 scan path の timing を壊さない。
- diagnostic 出力が上位 input event と混ざらないようにする。
