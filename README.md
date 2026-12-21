# BACnet Workbench Server

DockerでホストするBACnet/IPサーバーと、日本語のブラウザー操作GUIです。Device・Network Port・標準オブジェクトを構成し、実BACnet通信で値を公開します。別リポジトリのクライアント版と、第三者のBACnet/IPクライアントから利用できます。

**本実装は、標準機能すべての実装・BTL認証を完了したものではありません。** [対応範囲](docs/COVERAGE.md)では、実通信試験済み、ライブラリ依存・未検証、未統合を区別しています。機能カタログの「送信スキーマあり」は、サービスの動作保証や全オブジェクトのアルゴリズム実装を意味しません。

## 起動

LinuxのDocker EngineとDocker Composeを使用します。

~~~bash
git clone --branch feat/bacnet-workbench https://github.com/youkan-man/app-bacnet-server.git
cd app-bacnet-server
docker compose up --build -d
~~~

ブラウザーで `http://127.0.0.1:8080` を開き、「通信を開始」を押します。初期Device IDは100001、BACnet/UDPは `127.0.0.1:47808` です。HTTPとBACnetの公開先は、どちらも初期状態ではloopbackのみです。

同一ホストにクライアント版も起動する場合、クライアントGUIは `http://127.0.0.1:8081`、BACnet/UDPは `127.0.0.1:47809`、Device IDは100002を使用します。

~~~bash
git clone --branch feat/bacnet-workbench https://github.com/youkan-man/app-bacnet-client.git
cd app-bacnet-client
docker compose up --build -d
~~~

クライアントの探索先に `127.0.0.1:47808` を入力すると、このサーバーを参照できます。両者はHTTP経由の代理通信ではなく、独立したBACnet/UDPエンドポイントです。

## 初期オブジェクト

|識別子|名前|初期値・用途|
|---|---|---|
|analog-input,1|Zone temperature|22.4 °C|
|analog-output,1|Temperature setpoint|21.0 °C、優先順位配列対応|
|binary-value,1|Plant enable|inactive、優先順位配列対応|
|multi-state-value,1|Operating mode|1: Off / 2: Heating / 3: Cooling|

これらは設定で定義した試験用の値です。自動生成される架空の通信データではありません。値や通知は実BACnet処理を通ります。Device・Network Portは実行環境が管理し、object-listに含まれます。

## GUIでの操作

「オブジェクト」でローカル値・優先順位を参照できます。「デバイス」は他のBACnet機器の探索、「COV監視」は通知登録・更新・取消し、「サービス実行」は型付きJSONによるサービス要求です。「操作・通知履歴」には結果、エラー、COV通知を表示し、JSONで書き出せます。

書込み保護は次の二段階です。

1. サーバーがネットワークから変更要求を受け付けるには、停止中にプロファイルの `device.accept_network_writes` を `true` にして保存・再起動します。初期値は `false` です。
2. GUIから送信する変更要求は「書込ロック解除」で有効化し、対象・値・優先順位を確認して実行します。有効期間の既定値は600秒です。

優先値解除はBACnet Nullを指定優先順位で送信します。優先順位6は予約用途のため通常の書込みフォームでは使えません。タイムアウトした書込みは、機器側の適用結果が不明です。読取りで確認してから次の操作を判断してください。

## ネットワーク設定

通信停止後、「プロファイル」で `network.address` をホストの実IPv4アドレスとプレフィックス、UDPポートへ変更し、`allowed_networks` にGUI/APIから通信を許可する宛先CIDRを設定します。実機接続には管理者の許可を得たネットワークのみを使用してください。

`network.mode` は `normal`、`foreign`、`bbmd` を受け付けます。Foreign Deviceには `bbmd_address` と `foreign_ttl`、BBMDには `bbmd_peers` とブロードキャストの明示許可を設定します。これらはライブラリ経由の設定であり、多拠点実機との相互運用は未検証です。

ユニキャスト探索が初期値です。ブロードキャストは `allow_broadcast: true` と探索先 `*` を明示したときだけ利用します。サブネット越えの探索がDockerのポート転送だけで動くとは限りません。Linux host networkingを前提とし、Docker Desktop・IPv6・MS/TP・BACnet/SCの運用をこの版で保証しません。

CIDR制限はGUI/APIが開始する通信の制限であり、ホストのファイアウォールの代替ではありません。LANへbindしたサーバーの受信可否はネットワーク側でも制御してください。

## オブジェクト・個別仕様のカスタマイズ

`objects` に識別子、名前、プロパティ、commandable設定を追加します。標準オブジェクトのプロパティ名・型はGUIの機能カタログで参照できます。ただし、プロパティ定義しか存在しない型と、ローカル動作アルゴリズムを持つ型は区別しています。

`vendors` はVendor ID、独自Object Type ID、独自Property ID、型を宣言します。[サーバー例](examples/vendor-server.json)と[クライアント例](examples/vendor-client.json)を用意しています。例の39001はテスト用の値であり、実製品に割り当てられたVendor IDであるとは主張しません。実機・製品では適切に割り当てられたIDを使ってください。

拡張プロパティはreal、double、integer、unsigned、boolean、string、octets、date、time、object-identifierに対応します。Vendor IDはI-Amで学習するため、独自型の読書き前に対象を探索してください。同じスキーマを両側に読み込みます。Vendorスキーマの変更にはプロセスの再起動が必要です。

初回起動をファイルから設定するには、JSONまたはYAMLを読み取り専用マウントし、`WORKBENCH_PROFILE` を設定します。

~~~yaml
services:
  server:
    environment:
      WORKBENCH_PROFILE: /config/profile.json
    volumes:
      - ./examples/vendor-server.json:/config/profile.json:ro
~~~

この環境変数は保存済みプロファイルがない初回のみ有効です。既存の設定はGUIでインポート・保存してください。既存volumeを消して設定を変更する必要はありません。

設定から任意コードや式は実行しません。独自サービス処理、複合データ型、ベンダー固有アルゴリズムはコード拡張と追加試験を伴う別機能です。

## データと運用

設定はSQLiteとDocker named volumeへ保存します。保存にはrevisionの照合があり、同時編集の上書きを拒否します。プロファイル保存と監査イベントは同じトランザクションに入ります。

オブジェクトの運転値とpriority-arrayはプロセス内状態で、再起動後はプロファイルの初期値へ戻ります。エクスポートは設定ファイルの出力であり、BACnet Backup/Restoreサービスや稼働中デバイス全状態のバックアップではありません。通知・監査履歴は最大10000件です。長期トレンド保存を保証するものではありません。

1つの状態ディレクトリは1プロセスで使用します。uvicornの複数worker運用や、同じUDPポート・Device IDでの重複起動を避けてください。

## セキュリティ

認証付きTLSリバースプロキシを設置しない限り、GUIはloopback限定で使用してください。HTTP APIそのものにユーザーログイン/RBACはありません。Host/Origin検証やCSRF対策、書込み確認は認証の代わりではありません。BACnet/UDPと認証なしGUIをインターネットへ公開しないでください。

コンテナはUID 10001、権限追加なし、読み取り専用rootfsで実行します。既定ComposeにはDocker socketやホストの任意ディレクトリを渡しません。詳しくは[安全な運用](docs/SECURITY.md)を参照してください。

## 開発・試験

~~~bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest -q
python -m playwright install --with-deps chromium
python scripts/browser_check.py
bacnet-server
~~~

CIではモデル/保存/API試験、実UDPの探索・読書き・COV・Vendor拡張、実ブラウザー操作とスクリーンショット、Dockerビルド・非root起動を検証します。試験結果・ソース・画像はActionsの `bacnet-validation` アーティファクトへ保存します。CI成功はBTL認証や実設備での安全性保証ではありません。

[アーキテクチャ](docs/ARCHITECTURE.md) / [対応範囲](docs/COVERAGE.md) / [試験の読み方](docs/TESTING.md) / [残作業](docs/ROADMAP.md)

mainへの自動マージ、本番ホストへの自動デプロイ、既存インフラ設定の修正は行いません。
