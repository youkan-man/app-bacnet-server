BACnet Workbench - Windows x64 standalone
========================================

動作対象: Windows 10 / 11 の64ビット版。
Python、Docker、Node.jsのインストールは不要です。
このZIPのEXEをダブルクリックすると、既定ブラウザーで操作画面が開きます。

Server: BACnet-Server-windows-x64.exe  http://127.0.0.1:8080/
Client: BACnet-Client-windows-x64.exe  http://127.0.0.1:8081/
※このZIPには該当する役割のEXEだけが入っています。
ClientはBACnet機器へ直接通信します。Serverアプリの起動は不要です。
ブラウザーは操作画面です。通信処理はEXE内部で実行します。

終了: コンソールでCtrl+Cを押してください。
ブラウザーを閉じるだけではBACnet通信は終了しません。

保存先（アップデート・EXEの移動後も保持）:
  Server: %LOCALAPPDATA%\BACnetWorkbench\server
  Client: %LOCALAPPDATA%\BACnetWorkbench\client
設定・機器情報はworkbench.sqlite3、ログはlogs\workbench.logに保存します。
バックアップはアプリ終了後、保存先フォルダー全体をコピーしてください。
ZIPや一時展開フォルダーにユーザーデータは保存しません。

起動オプション:
  --no-browser          ブラウザーを自動で開かない
  --host 0.0.0.0        別PCから操作する場合のHTTP待受（既定127.0.0.1）
  --port 18080          HTTPポートを変更
  --state-dir "D:\BACnet\server"  保存先を指定
  --version             バージョン表示
  --help                オプション表示
WORKBENCH_HOST、WORKBENCH_PORT、WORKBENCH_STATE_DIR等の既存環境変数も使用できます。
明示した起動オプションは環境変数より優先されます。

BACnet通信:
操作画面で利用するNICとIPアドレスを選択し、BACnet通信を開始します。
HTTPの8080/8081は操作画面用で、BACnet/IPのUDPポートとは別です。
同一PCでServerとClientを起動する場合、同じローカルIP・UDPポートを
同時に使用しないよう、別IPまたは別UDPポートを選択してください。
Windows Defender Firewallの確認が出た場合、利用する信頼済みネットワークで
EXEの通信を許可してください。セキュリティ機能全体を無効にする必要はありません。

含まれる機能・検証範囲:
BACnet/IP、既存のIPv6/SC実装、およびWeb操作画面を同梱しています。
Windows CIでEXE自体を起動し、画面と静的ファイル、NIC一覧、UDP通信開始、
別プロセス間のWho-Is/I-Am、ReadProperty、設定の再起動後保持を確認します。
検証結果と依存ライブラリの実バージョンはBUILD-INFO.jsonを参照してください。
実設備・物理ネットワーク全体やIPv6/SC相互接続のWindows実機認証を意味しません。
既存のネイティブMS/TP（RS-485）ブリッジはLinux専用のため、このWindows版には
含まれません。WindowsでのCOMポート直結MS/TPには対応していません。

このEXEはコード署名されていません。Windowsや組織のポリシーで警告・ブロックが
出る可能性があります。配布元とSHA256SUMS.txtを確認し、組織の規則に従ってください。
SHA-256確認例（PowerShell）:
  Get-FileHash .\BACnet-Server-windows-x64.exe -Algorithm SHA256
Clientの場合はファイル名をBACnet-Client-windows-x64.exeに読み替えてください。

再配布ライブラリのライセンス: THIRD-PARTY-NOTICES.txt
