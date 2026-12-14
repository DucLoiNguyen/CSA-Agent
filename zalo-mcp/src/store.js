// Truy vấn CHỈ ĐỌC vào SQLite của zalo-logger. Không bao giờ ghi, không tạo bảng, không đổi pragma.
// Logger (zalo-logger) là nơi duy nhất ghi DB; SQLite chạy WAL nên đọc song song an toàn.
import Database from "better-sqlite3";
import { addDays, describe, parseDay, startOfDay, zonedParts } from "../../zalo-logger/src/format.js";

// Tin hệ thống của thao tác thu hồi/xoá: trạng thái đã nằm ở cột recalled (giống export-hermes).
const SKIP_TYPES = ["chat.undo", "chat.delete"];
const SKIP_SQL = SKIP_TYPES.map((t) => `'${t}'`).join(",");

export const LIMITS = { messages: 500, search: 200, searchDays: 92 };

const pad = (n) => String(n).padStart(2, "0");

/** ms -> ISO 8601 theo múi giờ tz, vd 2026-12-14T14:35:02+07:00 */
export function isoLocal(ms, tz) {
  const p = zonedParts(ms, tz);
  const offMin = Math.round((Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) - Math.floor(ms / 1000) * 1000) / 60000);
  const sign = offMin >= 0 ? "+" : "-";
  const a = Math.abs(offMin);
  return `${p.y}-${pad(p.mo)}-${pad(p.d)}T${pad(p.h)}:${pad(p.mi)}:${pad(p.s)}${sign}${pad(Math.floor(a / 60))}:${pad(a % 60)}`;
}

/**
 * Mốc thời gian (ms) từ "today" | "yesterday" | "YYYY-MM-DD" | ISO 8601.
 * Ngày không kèm giờ: `from` = 00:00 của ngày đó, `to` = 00:00 ngày hôm sau (tức là gồm cả ngày đó).
 */
export function parseTime(input, tz, { end = false, now = Date.now() } = {}) {
  const s = String(input).trim();
  if (s === "now") return now;
  if (s === "today" || s === "yesterday" || /^\d{4}-\d{2}-\d{2}$/.test(s)) {
    const day = parseDay(s, tz, now);
    return startOfDay(end ? addDays(day, 1) : day, tz);
  }
  const ms = Date.parse(s);
  if (!Number.isFinite(ms)) throw new Error(`Thời gian không hợp lệ: "${s}" (dùng YYYY-MM-DD, today, yesterday hoặc ISO 8601)`);
  return ms;
}

/** Bỏ dấu tiếng Việt + chữ thường, để tìm "hoa don" khớp "Hoá đơn". */
export function fold(s) {
  return String(s ?? "")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

const encodeCursor = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
function decodeCursor(c, keys) {
  try {
    const o = JSON.parse(Buffer.from(String(c), "base64url").toString("utf8"));
    if (keys.every((k) => k in o)) return o;
  } catch {
    /* rơi xuống lỗi bên dưới */
  }
  throw new Error("cursor không hợp lệ: dùng đúng giá trị nextCursor/cursor server trả về");
}

function parseContent(json) {
  try {
    return JSON.parse(json);
  } catch {
    return null;
  }
}

/**
 * @param {object} o
 * @param {string} o.dbFile        đường dẫn zalo-logs.db
 * @param {string} [o.timezone]    múi giờ hiển thị
 * @param {string[]} [o.hiddenGroups] ID nhóm không bao giờ trả ra (vd nhóm nội bộ CSA)
 */
export function openStore({ dbFile, timezone = "Asia/Ho_Chi_Minh", hiddenGroups = [] }) {
  const db = new Database(dbFile, { readonly: true, fileMustExist: true });
  const hidden = new Set(hiddenGroups.map(String));
  const tz = timezone;

  const toMessage = (r) => {
    const content = parseContent(r.contentJson);
    const d = describe(r.msgType, content, !!r.recalled);
    const m = {
      group_id: r.groupId,
      group_name: r.groupName ?? null,
      msg_id: r.msgId,
      time: isoLocal(r.ts, tz),
      ts: r.ts,
      sender_id: r.senderId,
      sender_name: r.senderName,
      type: r.msgType,
      kind: d.kind,
      text: d.text,
      recalled: !!r.recalled,
    };
    if (d.fileName) m.file_name = d.fileName;
    return m;
  };

  const SELECT = `
    SELECT m.rowid AS rid, m.group_id AS groupId, g.name AS groupName, m.msg_id AS msgId,
           m.sender_id AS senderId, m.sender_name AS senderName, m.msg_type AS msgType,
           m.content_json AS contentJson, m.ts, m.recalled
      FROM messages m LEFT JOIN groups g ON g.group_id = m.group_id`;

  const allGroups = () =>
    db
      .prepare(
        `SELECT g.group_id AS id, g.name AS name, COUNT(m.msg_id) AS messageCount, MAX(m.ts) AS lastTs
           FROM groups g LEFT JOIN messages m ON m.group_id = g.group_id AND m.msg_type NOT IN (${SKIP_SQL})
          GROUP BY g.group_id ORDER BY g.name`
      )
      .all()
      .filter((g) => !hidden.has(String(g.id)));

  /** Nhận ID hoặc tên nhóm (không phân biệt hoa thường/dấu); nhóm bị ẩn coi như không tồn tại. */
  function resolveGroup(input) {
    const key = String(input ?? "").trim();
    const groups = allGroups();
    const byId = groups.find((g) => String(g.id) === key);
    if (byId) return byId;
    const f = fold(key);
    const exact = groups.filter((g) => fold(g.name) === f);
    const hits = exact.length ? exact : groups.filter((g) => fold(g.name).includes(f));
    if (hits.length === 1) return hits[0];
    if (hits.length === 0) throw new Error(`Không tìm thấy nhóm "${key}". Gọi list_groups để xem nhóm có sẵn.`);
    throw new Error(`"${key}" khớp nhiều nhóm: ${hits.map((g) => `${g.name} (${g.id})`).join(", ")}. Dùng ID nhóm.`);
  }

  function range(from, to, defaultFrom, now) {
    const fromMs = from ? parseTime(from, tz, { now }) : defaultFrom;
    const toMs = to ? parseTime(to, tz, { end: true, now }) : now + 1;
    if (!(fromMs < toMs)) throw new Error("`from` phải trước `to`");
    return { fromMs, toMs };
  }

  return {
    timezone: tz,

    listGroups() {
      return allGroups().map((g) => ({
        id: String(g.id),
        name: g.name,
        message_count: g.messageCount,
        last_message_at: g.lastTs ? isoLocal(g.lastTs, tz) : null,
      }));
    },

    /** Tin của một nhóm theo thời gian tăng dần, phân trang bằng cursor (ts, msg_id). */
    getMessages({ group, from, to, limit = 100, cursor, now = Date.now() }) {
      const g = resolveGroup(group);
      const { fromMs, toMs } = range(from, to, startOfDay(parseDay("today", tz, now), tz), now);
      const n = Math.min(Math.max(1, limit | 0), LIMITS.messages);
      let after = { ts: fromMs - 1, id: "￿" };
      if (cursor) {
        const c = decodeCursor(cursor, ["ts", "id"]);
        after = { ts: Number(c.ts), id: String(c.id) };
      }
      const rows = db
        .prepare(
          `${SELECT}
            WHERE m.group_id = ? AND m.ts >= ? AND m.ts < ? AND m.msg_type NOT IN (${SKIP_SQL})
              AND (m.ts > ? OR (m.ts = ? AND m.msg_id > ?))
            ORDER BY m.ts, m.msg_id LIMIT ?`
        )
        .all(String(g.id), fromMs, toMs, after.ts, after.ts, after.id, n + 1);
      const more = rows.length > n;
      const page = rows.slice(0, n);
      const last = page.at(-1);
      return {
        group: { id: String(g.id), name: g.name },
        from: isoLocal(fromMs, tz),
        to: isoLocal(toMs, tz),
        messages: page.map(toMessage),
        nextCursor: more && last ? encodeCursor({ ts: last.ts, id: last.msgId }) : null,
      };
    },

    /** Tìm không dấu, không phân biệt hoa thường; mới nhất trước. */
    searchMessages({ query, group, from, to, limit = 50, now = Date.now() }) {
      const q = fold(query);
      if (!q) throw new Error("query trống");
      const { fromMs, toMs } = range(from, to, now - 30 * 86400_000, now);
      if (toMs - fromMs > LIMITS.searchDays * 86400_000) throw new Error(`Khoảng tìm tối đa ${LIMITS.searchDays} ngày`);
      const n = Math.min(Math.max(1, limit | 0), LIMITS.search);
      const ids = group ? [String(resolveGroup(group).id)] : allGroups().map((g) => String(g.id));
      if (!ids.length) return { query, messages: [], truncated: false };
      const stmt = db.prepare(
        `${SELECT}
          WHERE m.group_id IN (${ids.map(() => "?").join(",")}) AND m.ts >= ? AND m.ts < ?
            AND m.msg_type NOT IN (${SKIP_SQL}) AND m.recalled = 0
          ORDER BY m.ts DESC, m.msg_id DESC`
      );
      const out = [];
      let truncated = false;
      for (const r of stmt.iterate(...ids, fromMs, toMs)) {
        const msg = toMessage(r);
        if (!fold(`${msg.text} ${msg.sender_name ?? ""}`).includes(q)) continue;
        if (out.length === n) {
          truncated = true;
          break;
        }
        out.push(msg);
      }
      return { query, from: isoLocal(fromMs, tz), to: isoLocal(toMs, tz), messages: out, truncated };
    },

    /**
     * Tin mới ghi vào DB sau cursor (theo rowid, nên không sót tin bù có ts cũ).
     * Không có cursor: trả cursor hiện tại, không trả tin cũ.
     */
    getNewMessages({ cursor, group, limit = 100 }) {
      const maxRowid = db.prepare("SELECT COALESCE(MAX(rowid), 0) AS m FROM messages").get().m;
      if (!cursor) return { messages: [], cursor: encodeCursor({ rid: maxRowid }), hasMore: false };
      const { rid } = decodeCursor(cursor, ["rid"]);
      const n = Math.min(Math.max(1, limit | 0), LIMITS.messages);
      const gid = group ? String(resolveGroup(group).id) : null;
      // Lấy theo lô rowid rồi lọc nhóm ẩn trong JS, để cursor luôn tiến kể cả khi lô toàn tin bị ẩn.
      const rows = db
        .prepare(`${SELECT} WHERE m.rowid > ? ORDER BY m.rowid LIMIT ?`)
        .all(Number(rid), n);
      const msgs = rows
        .filter((r) => !SKIP_TYPES.includes(r.msgType) && !hidden.has(String(r.groupId)))
        .filter((r) => !gid || String(r.groupId) === gid)
        .map(toMessage);
      const newRid = rows.length ? rows.at(-1).rid : Math.min(Number(rid), maxRowid);
      return { messages: msgs, cursor: encodeCursor({ rid: newRid }), hasMore: rows.length === n };
    },

    close: () => db.close(),
  };
}
