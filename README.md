# BACnet Workbench Server 0.2.1

DockerでホストするBACnetサーバーと日本語の操作GUIです。独立したクライアント版と実BACnet通信で接続します。

**全標準機能・全BIBBの適合やBTL認証を完了した製品ではありません。** 実装・試験済みの範囲と残件は [COVERAGE.md](docs/COVERAGE.md) に分けて記録しています。

## 0.5 操作画面

メニューを「接続」「データ操作」「機器機能」「保守」「開発」に分類しました。
常駐ヘッダーはなく、デバイス作成・編集・オブジェクト詳細は独立した画面です。
一覧に戻ると検索・ページ位置を維持します。

クライアントの「BACnet接続」から接続を追加し、接続名・宛先・通信方式・ローカル
インターフェースを入力して「保存して接続」を押します。保存とBACnet設定を別々に
操作する必要はありません。再接続失敗時は両方の設定を保持して旧接続へ復旧を試みます。
古い宛先のみの登録も編集画面で引き継げます。接続元アドレスはアプリ側に存在するものを
選択してください。画面上の接続状態はローカル通信の状態で、遠隔機器の応答保証ではありません。

証明書・バックアップ・操作履歴・通信診断はそれぞれ独立しています。認証・ユーザー権限・
確認モーダル・操作画面での接続先再入力は追加していません。

## 0.4: サーバー用デバイスホスティング

サーバーの開始画面は「ホストデバイス」です。デバイスを作成し、「管理」から
オブジェクトを追加して公開できます。Device ID・通信設定・オブジェクト・公開状態・
保存データはデバイスごとに独立し、複数を同時公開できます。既存volumeは
最初のデバイスとして引き継ぎます。公開停止、現在値変更、デバイス削除も画面から行えます。

クライアントは「BACnet接続」で一度設定した接続先を上部で選び、探索・
読書き・COV・アラーム・スケジュール・ファイル等で共通利用します。他の画面で
アドレスを再入力する必要はありません。確認モーダルと画面離脱確認は撤去しました。

[操作・保存範囲と技術的な制約](docs/HOSTED-DEVICES.md) を参照してください。

## 0.3: ネイティブMS/TP

Linuxのシリアルデバイスを直接利用するMS/TPを追加しました。トークン・CRC・
RS-485処理は固定コミットのbacnet-stackを独立した補助プロセスで実行し、
アプリとNPDUを交換します。IPへの変換や模擬応答は行いません。
プロファイル画面の「MS/TP シリアル接続」で設定を編集できます。

~~~bash
export BACNET_MSTP_DEVICE=/dev/ttyUSB0
export BACNET_MSTP_GID=$(stat -c %g "$BACNET_MSTP_DEVICE")
docker compose -f compose.yaml -f compose.mstp.yaml up --build -d
~~~

コンテナ内のポートは `/dev/bacnet-mstp` です。通信を停止し、MS/TPフォームで
自局MAC・ボーレート・最大マスターMAC・最大フレーム数を設定、JSONへ反映して
保存・通信開始します。探索先には相手の十進MAC、ブロードキャストには `*` を
指定します。設定画面で実際のフレーム・CRC・トークンカウンターも取得できます。

追加権限は指定したデバイスの所有グループのみで、privilegedやDocker socketは
使用しません。自動方向制御対応のRS-485アダプターを前提とします。
実RS-485配線・終端・方向制御・メーカー機器の相互運用は未検証です。
[MS/TP運用と試験範囲](docs/MS-TP.md)を確認してください。

## 起動

Linux Docker Engine／Composeを使用します。HTTPは既定で `0.0.0.0:8080` に公開します。BACnetは別のUDPエンドポイント
`0.0.0.0:47808` を持ち、通信は手動開始、ネットワークからの書込みは初期状態で拒否です。

```bash
git clone --branch main https://github.com/youkan-man/app-bacnet-server.git
cd app-bacnet-server
docker compose up --build -d
```

GUIは `http://<アプリホストのIP>:8080`（同一ホストでは `http://127.0.0.1:8080`）、
初期Device IDは100001です。Webの公開先とBACnetの接続先は別に設定します。「通信を開始」を押します。クライアント版は別リポジトリで起動し、GUI8081／UDP47809／Device ID100002を使います。

初期オブジェクトは室温Analog Input、設定温度Analog Output、運転Binary Value、運転モードMulti-state Valueです。優先順位配列とNullによる解除を利用できます。値は試験用に設定した値であり、通信成功や通知を模擬生成しません。

## 0.2の追加機能

|分野|内容|
|---|---|
|通信|BACnet/SCノード、TLS 1.3相互認証、プライマリ／フェイルオーバーハブ、IPv6 normalノードとVMAC解決|
|アラーム|実際のOut-of-Rangeイベント、GetEventInformation／GetAlarmSummary、時刻を照合したAcknowledgeAlarm、通知受信|
|スケジュール|週間・日付例外・既定値・出力先のフォーム、実Schedule動作、Calendar、遠隔読書き|
|ファイル・履歴|永続FileのAtomicRead/Write、永続TrendLogとReadRangeの位置／番号／時刻指定|
|保全|設定・ファイル・トレンドの整合性付きスナップショット、停止中の原子的復元、HMAC監査チェーン検証|
|拡張|Vendor独自型・プロパティ、標準値オブジェクトの実行中Create/Delete、List型のAdd/Remove|

設定例は [operational-server.json](examples/operational-server.json)、[IPv6](examples/ipv6-server.json)、[SC](examples/sc-server.json)、[Vendor拡張](examples/vendor-server.json) にあります。初回は読み取り専用マウント＋ `WORKBENCH_PROFILE` で初期化できます。既存volumeの設定はGUIのプロファイルでインポート・保存してください。

## 操作画面へのアクセス

ログイン、アカウント、ユーザーロール、権限制御はありません。GUIを開くと操作画面が直接表示され、すべてのAPIを同じ条件で使用できます。初期アカウントの作成や認証用Composeは不要です。

LANからそのままアクセスできます。`WORKBENCH_HOST` はWebのlisten先だけを変更し、
BACnetのネットワークや宛先を制限しません。Host許可リストの既定値は `*` です。
ログインを要求しませんが、閉域ネットワーク・ファイアウォールで到達範囲を管理してください。接続できる利用者は構成変更・証明書管理・バックアップ復元を含む全操作を実行できます。[SECURITY.md](docs/SECURITY.md) を参照してください。

旧版の認証用Compose・アカウント作成CLIは削除されています。更新時は通常の `compose.yaml` のみで再構築してください。state volumeは削除不要です。旧アカウントファイルは読み込まず、既存の構成・File・TrendLog・監査履歴は変更しません。

## 書込み

サーバーへ変更要求を送る場合は、通信停止中に `device.accept_network_writes: true` を設定して保存・再開します。GUIの送信操作にはさらに「書込ロック解除」と対象確認が必要です。解除はアプリ全体で共有する誤操作防止状態で、既定600秒です。停止時に解除状態をリセットします。

優先値解除にはBACnet Nullを使用します。優先順位6は予約用途なので通常フォームでは使用しません。書込みタイムアウトの適用結果は不明です。読取りで確認し、自動再送しないでください。WPMは相手機器の実装によって途中まで適用される場合があります。

## ネットワーク

IPv4では `network.address` にホストのIPv4／プレフィックス／UDPポート、`allowed_networks` は空配列が既定で宛先制限なしです。必要な場合だけ許可CIDRを指定します。ブロードキャストは `allow_broadcast: true` と探索先 `*` で明示します。Foreign Device／BBMD設定はloopbackで登録・配信を試験していますが、実サブネット間の相互運用は別途検証が必要です。

IPv6は `transport: ipv6`、`address: "[::1]:47808"` 等、重複しない3バイトの `ipv6_vmac` を設定します。CIDR制限は任意です。APIはIPv6アドレスから実BVLL要求でVMACを解決します。リンクローカル／マルチキャストには `ipv6_interface` を明示します。IPv6 Foreign Device／BBMDは未統合です。

BACnet/SCは `transport: sc`、6バイトVMAC、永続Device UUID、許可CIDR内の `wss://literal-IP:port` ハブURIを指定します。SCでGUIの宛先となるのはVMACです。ハブ機能を本ツールがホストするわけではなく、既存のSCハブへ接続します。プロキシ環境変数による暗黙の転送は拒否します。

```bash
docker compose -f compose.yaml -f compose.sc.yaml up -d
```

停止中にSCプロファイルを保存し、「証明書・保全」でCSRを生成します。管理するCAで署名した運用証明書と発行者証明書を登録して有効化し、通信を開始します。秘密鍵はサーバー内に留まり、GUI・API・バックアップから出力しません。証明書更新は検証後に世代を原子的に切り替えます。CRLを使う場合はホスト管理者が有効世代へ配置します。[SC運用](docs/SECURE-CONNECT.md) を参照してください。

## 個別仕様・動作オブジェクト

`objects` と `vendors` で標準型・独自型・プロパティを宣言します。スクリプトや式の評価は行いません。独自型の操作前にWho-Is／I-AmでVendor IDを学習し、両側で同じ型定義をロードしてください。登録済みVendor定義の変更には再起動が必要です。

`schedules`、`calendars`、`files`、`trends`、`alarms` には型付きの設定を使用します。ScheduleとCalendarのフォームは、具体日付とプリミティブ値の編集を扱います。任意の週日パターン・外部Calendar参照・全複合型をフォームで黙って簡略化しません。未対応のパターンは書込みを拒否し、取得したJSONを残します。

CreateObjectはAnalog Value／Binary Value／Multi-state Valueを、DeleteObjectはその実行中に作成したオブジェクトを扱います。設定済みオブジェクトは誤削除を防ぐためプロファイルで管理します。ネットワーク経由の作成・削除、Schedule／Calendarの遠隔変更は実行中の状態であり、永続化はプロファイル保存とは別です。

## データと監査

SQLiteを1プロセスが所有し、構成保存はrevision照合で競合を拒否します。File内容とTrendLogの記録・カウンターは再起動を越えて保持します。保持容量は設定上限で制限されます。

監査イベントは操作・結果をHMACチェーンで記録します。新しい記録にユーザー・ロールは付与しません。旧履歴は改変せず検証を継続します。別の鍵を知らずにDBだけを書き換えた場合の検出に対応しますが、DBと鍵を支配する管理者や一致したバックアップへの巻戻しは、独立保管したチェックポイントなしでは防げません。既存版の履歴は移行時点の基準であり、過去の真正性を遡って証明しません。

「証明書・保全」のスナップショットは構成・永続File・TrendLogを含み、証明書秘密鍵と監査鍵を含みません。復元は停止中・明示確認・revision照合付きで一括適用し、監査履歴は巻き戻しません。これはBACnet標準のDevice Backup/Restore状態機械そのものではありません。

## 開発と検証

Python 3.13以上が必要です。

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest -q
python -m playwright install --with-deps chromium
python scripts/browser_check.py
python scripts/browser_operations.py
```

CIは実UDP・IPv6・TLS/WebSocket、認証なしの全操作・Cookie非依存、永続化・整合性、ブラウザー操作・画像、Docker起動を検証します。実機・物理MS/TP・BTL適合試験の代替にはなりません。本番ホストへの自動デプロイは行いません。検証済み変更はPRで確認してmainへ反映します。

[対応表](docs/COVERAGE.md) / [残件](docs/ROADMAP.md) / [設計](docs/ARCHITECTURE.md) / [試験](docs/TESTING.md)

## 動的接続先・通信インターフェース（0.3.1）

「BACnet接続」には、Web公開先、BACnet側のローカル通信設定、
遠隔機器の接続先を別々に表示します。Webポートを変更せずに、アプリホストの
別NIC・VPNインターフェース・ルート到達可能な遠隔BACnetネットワークを利用できます。

「保存した接続先」に名前・方式・IP/DNS名またはMAC・任意のDevice IDを登録できます。
追加・編集・削除は即時保存され、コンテナ再ビルド・アプリ再起動は不要です。
「使用」はそのブラウザーの探索・参照・書込み・COV・アラーム・履歴・ファイル画面へ
宛先を反映します。宛先だけの切替は通信を止めず、別ブラウザーを勝手に切り替えません。
既存COVは元の機器を監視し続けます。書込み時には対象を再確認してください。

IPv4/IPv6宛先はDNS名でも指定でき、各要求で再解決します。許可CIDRを指定した場合は
解決後のIPに対して検査します。複数IPの中から許可される1つを選び、失敗した書込みを
別のIPへ自動再送しません。SCの機器宛先はVMAC、ハブは従来どおりWSSのIP設定です。

ローカルNIC・UDPポート・通信方式・BBMD・SCハブ・MS/TP設定の変更は、
「通信設定を適用」でBACnetだけを再接続します。Webサーバーと開いている画面は維持します。
進行中要求を待ち、COVを終了し、書込解除をリセットしてから新設定へ切り替えます。
新しい通信が起動できない場合は保存済み設定を維持し、以前の通信が稼働していた場合は
再接続を試みます。元のインターフェース自体が消えた場合などは、復旧失敗も明示します。
再接続ではローカルオブジェクトを再作成するため、揮発値はプロファイル初期値へ戻ります。

既存volumeの通信プロファイルは勝手に上書きしません。以前のloopback/CIDR設定がある場合も、
この画面からNICを選び、不要な「宛先CIDRを制限する」を外して適用できます。
接続先一覧はSQLiteに永続保存されます。現行Workbenchスナップショットには
接続先一覧は含まれず、ネットワーク設定を含むプロファイル・File/TrendLogが対象です。

NIC一覧はアプリが動作するネットワーク名前空間の実インターフェースです。
遠隔機器のIPをローカルbind欄へ指定することはできません。遠隔ネットワークへの
OSルート/VPN/ファイアウォールは別途必要で、Web公開先を変更しても自動作成されません。
サブネット越えの探索には適切なBBMD/Foreign Device構成等が必要です。
