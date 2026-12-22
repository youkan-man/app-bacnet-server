"use strict";
// Pure BACnet value presentation. Unsupported patterns must never be silently
// narrowed into concrete dates/times by an operator form.
(function (root) {
  const weekdays = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
  function concreteDate(value) {
    let year, month, day, weekday;
    if (Array.isArray(value)) {
      if (value.length !== 4 || !value.every(Number.isInteger)) throw new Error("不正なBACnet日付です。");
      [year, month, day, weekday] = value;
      if (year < 0 || year > 254) throw new Error("日付パターンはJSONプロパティ画面で編集してください。");
      year += 1900;
      if (weekday === 255) weekday = undefined;
      else if (weekday < 1 || weekday > 7) throw new Error("不正なBACnet曜日です。");
      else weekday %= 7;
    } else {
      const match = String(value).match(/^(\d{4})-(\d\d)-(\d\d)(?: (sun|mon|tue|wed|thu|fri|sat))?$/);
      if (!match) throw new Error("日付パターンはJSONプロパティ画面で編集してください。");
      [year, month, day] = match.slice(1, 4).map(Number);
      weekday = match[4] ? weekdays.indexOf(match[4]) : undefined;
    }
    const date = new Date(Date.UTC(year, month - 1, day));
    if (year < 1900 || year > 2154 || date.getUTCFullYear() !== year || date.getUTCMonth() + 1 !== month ||
        date.getUTCDate() !== day || (weekday !== undefined && date.getUTCDay() !== weekday)) {
      throw new Error("不正な日付、曜日の不一致、または未対応の日付パターンです。");
    }
    return [year, String(month).padStart(2, "0"), String(day).padStart(2, "0")].join("-");
  }
  function concreteTime(value) {
    let parts;
    if (Array.isArray(value)) {
      if (value.length !== 4 || !value.every(Number.isInteger)) throw new Error("不正なBACnet時刻です。");
      parts = value;
    } else {
      const match = String(value).match(/^(\d\d):(\d\d)(?::(\d\d)(?:\.(\d\d))?)?$/);
      if (!match) throw new Error("時刻パターンはJSONプロパティ画面で編集してください。");
      parts = match.slice(1).map(part => Number(part || 0));
    }
    if (parts[0] < 0 || parts[0] > 23 || parts[1] < 0 || parts[1] > 59 || parts[2] < 0 || parts[2] > 59 || parts[3] !== 0) {
      throw new Error("小数秒や時刻パターンはJSONプロパティ画面で編集してください。");
    }
    return parts.slice(0, 3).map(value => String(value).padStart(2, "0")).join(":");
  }
  function scheduleScalar(value) {
    if (value === "active") return 1;
    if (value === "inactive") return 0;
    if (value === null || typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value))) return value;
    throw new Error("このScheduleの値型はフォーム編集対象外です。");
  }
  function timestampText(stamp) {
    try {
      const datetime = stamp?.datetime || stamp?.["date-time"] || (stamp?.date && stamp?.time ? stamp : null);
      if (datetime) return concreteDate(datetime.date) + " " + String(datetime.time);
      if (stamp?.time) return String(stamp.time);
      if (stamp?.["sequence-number"] !== undefined) return "Sequence " + stamp["sequence-number"];
    } catch (_) { /* Preserve unsupported raw patterns for inspection. */ }
    return JSON.stringify(stamp) ?? "—";
  }
  function requiredProperties(rows, required) {
    if (!Array.isArray(rows)) throw new Error("不正なプロパティ読取り応答です。");
    const values = Object.create(null);
    for (const key of required) {
      const matches = rows.filter(row => row && row.property_id === key);
      if (matches.length !== 1 || matches[0].error !== false || !Object.hasOwn(matches[0], "value")) {
        throw new Error("プロパティを取得できませんでした: " + key + "。空の設定として上書きできません。");
      }
      values[key] = matches[0].value;
    }
    return values;
  }
  root.BACnetValueFormats = Object.freeze({concreteDate, concreteTime, scheduleScalar, timestampText, requiredProperties});
  if (typeof module !== "undefined" && module.exports) module.exports = root.BACnetValueFormats;
})(globalThis);
