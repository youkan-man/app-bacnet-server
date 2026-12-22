"use strict";
// Integrity-covered JSON is opaque text in the browser. JSON.parse/stringify
// changes 21.0 to 21, -0.0 to 0, and integers beyond Number.MAX_SAFE_INTEGER.
// Inspect metadata separately; never use that parsed copy as restore content.
(function (root) {
  const MAX_BYTES = 24 * 1024 * 1024;
  function inspect(source) {
    if (typeof source !== "string" || new TextEncoder().encode(source).length > MAX_BYTES) {
      throw new Error("バックアップは24 MiB以下のJSONファイルを指定してください。");
    }
    const value = JSON.parse(source);
    if (!value || Array.isArray(value) || value.format !== "bacnet-workbench-snapshot-v1" ||
        typeof value.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(value.sha256)) {
      throw new Error("有効なWorkbenchバックアップではありません。");
    }
    return Object.freeze({sha256: value.sha256, format: value.format});
  }
  function restoreBody(source, revision) {
    inspect(source); // Reject invalid/trailing JSON before embedding raw text.
    if (!Number.isSafeInteger(revision) || revision < 1) {
      throw new Error("設定リビジョンを再取得してください。");
    }
    return '{"snapshot":' + source + ',"expected_revision":' + revision + ',"confirm":"RESTORE"}';
  }
  root.BACnetSnapshotTransport = Object.freeze({inspect, restoreBody});
  if (typeof module !== "undefined" && module.exports) module.exports = root.BACnetSnapshotTransport;
})(globalThis);
