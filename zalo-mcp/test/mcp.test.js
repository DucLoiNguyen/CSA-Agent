// Test bằng SQLite giả (cùng cấu trúc bảng với zalo-logger), không cần mạng hay Zalo.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, before, describe, test } from "node:test";
import Database from "better-sqlite3";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { fold, isoLocal, openStore, parseTime } from "../src/store.js";
import { createHttpServer, loadSettings } from "../src/server.js";

const TZ = "Asia/Ho_Chi_Minh";
const TOKEN = "test-token-0123456789abcdef";
const T0 = Date.parse("2026-12-14T08:00:00+07:00");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "zalo-mcp-"));
const dbFile = path.join(dir, "zalo-logs.db");

function makeDb() {
  const db = new Database(dbFile);
  db.pragma("journal_mode = WAL");
  db.exec(`
    CREATE TABLE groups (group_id TEXT PRIMARY KEY, name TEXT NOT NULL, updated_at INTEGER NOT NULL);
    CREATE TABLE messages (group_id TEXT NOT NULL, msg_id TEXT NOT NULL, sender_id TEXT, sender_name TEXT,
      msg_type TEXT, content_json TEXT, ts INTEGER NOT NULL, recalled INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY (group_id, msg_id));`);
  const g = db.prepare("INSERT INTO groups VALUES (?, ?, 0)");
  g.run("111", "Khách hàng Quảng Ngãi");
  g.run("222", "Cục Pháp Chế");
  g.run("999", "Nội bộ CSA");
  return db;
}
let n = 0;
function add(db, group, text, { ts = T0 + n * 60_000, type = "webchat", recalled = 0, sender = "Khách" } = {}) {
  n += 1;
  db.prepare("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?)").run(
    group, `m${n}`, `u${n}`, sender, type, JSON.stringify(text), ts, recalled
  );
}

let writer;
let store;
before(() => {
  writer = makeDb();
  add(writer, "111", "Cho em hỏi hoá đơn tháng 11");
  add(writer, "111", "Dạ anh chờ chút", { sender: "CSA Lan" });
  add(writer, "222", "Lỗi đăng nhập Clex");
  add(writer, "999", "Tin nội bộ hoá đơn");
  add(writer, "111", "tin đã thu hồi", { recalled: 1 });
  add(writer, "111", "", { type: "chat.undo" });
  add(writer, "111", { title: "baocao.pdf", href: "https://x" }, { type: "share.file" });
  store = openStore({ dbFile, timezone: TZ, hiddenGroups: ["999"] });
});
after(() => {
  store?.close();
  writer?.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

describe("tiện ích", () => {
  test("fold bỏ dấu và đ", () => assert.equal(fold("  Hoá ĐƠN  Điện "), "hoa don dien"));
  test("isoLocal theo +07:00", () => assert.equal(isoLocal(T0, TZ), "2026-12-14T08:00:00+07:00"));
  test("parseTime: ngày, to gồm cả ngày", () => {
    const from = parseTime("2026-12-14", TZ);
    const to = parseTime("2026-12-14", TZ, { end: true });
    assert.equal(to - from, 86400_000);
    assert.equal(isoLocal(from, TZ), "2026-12-14T00:00:00+07:00");
    assert.throws(() => parseTime("hôm qua", TZ), /không hợp lệ/);
  });
});

describe("store", () => {
  test("list_groups ẩn nhóm nội bộ, không đếm tin hệ thống", () => {
    const gs = store.listGroups();
    assert.deepEqual(gs.map((g) => g.id).sort(), ["111", "222"]);
    assert.equal(gs.find((g) => g.id === "111").message_count, 4);
  });

  test("get_messages: phân trang, bỏ chat.undo, tin thu hồi bị che", () => {
    const p1 = store.getMessages({ group: "111", from: "2026-12-14", to: "2026-12-14", limit: 2, now: T0 + 3600_000 });
    assert.equal(p1.messages.length, 2);
    assert.ok(p1.nextCursor);
    const p2 = store.getMessages({ group: "111", from: "2026-12-14", to: "2026-12-14", limit: 2, cursor: p1.nextCursor });
    assert.deepEqual(p2.messages.map((m) => m.text), ["[Tin nhắn đã thu hồi]", "[Tập tin: baocao.pdf]"]);
    assert.equal(p2.messages[1].file_name, "baocao.pdf");
    assert.equal(p2.nextCursor, null);
    assert.equal(p1.messages[0].time, "2026-12-14T08:00:00+07:00");
  });

  test("tìm nhóm theo tên không dấu; nhóm ẩn coi như không có", () => {
    assert.equal(store.getMessages({ group: "quang ngai", from: "2026-12-14", to: "2026-12-14" }).group.id, "111");
    assert.throws(() => store.getMessages({ group: "999" }), /Không tìm thấy nhóm/);
    assert.throws(() => store.getMessages({ group: "Nội bộ CSA" }), /Không tìm thấy nhóm/);
  });

  test("search_messages: không dấu, không lộ nhóm ẩn và tin thu hồi", () => {
    const r = store.searchMessages({ query: "hoa don", from: "2026-12-01", to: "2026-12-14" });
    assert.deepEqual(r.messages.map((m) => m.msg_id), ["m1"]);
    assert.equal(store.searchMessages({ query: "thu hồi", from: "2026-12-01", to: "2026-12-14" }).messages.length, 0);
    assert.throws(() => store.searchMessages({ query: "x", from: "2026-01-01", to: "2026-12-14" }), /tối đa/);
  });

  test("get_new_messages: lần đầu chỉ trả cursor, sau đó nhận tin mới kể cả tin bù ts cũ", () => {
    const first = store.getNewMessages({});
    assert.equal(first.messages.length, 0);
    add(writer, "222", "tin mới");
    add(writer, "999", "tin nội bộ mới");
    add(writer, "111", "tin bù cũ", { ts: T0 - 86400_000 });
    const r = store.getNewMessages({ cursor: first.cursor });
    assert.deepEqual(r.messages.map((m) => m.text), ["tin mới", "tin bù cũ"]);
    assert.equal(store.getNewMessages({ cursor: r.cursor }).messages.length, 0);
    assert.throws(() => store.getNewMessages({ cursor: "rác" }), /cursor không hợp lệ/);
  });

  test("store mở chỉ đọc", () => {
    const ro = new Database(dbFile, { readonly: true, fileMustExist: true });
    assert.throws(() => ro.exec("CREATE TABLE x (a)"), /readonly/);
    ro.close();
  });
});

describe("loadSettings", () => {
  test("ẩn internalGroups trong config logger + MCP_HIDE_GROUPS", () => {
    const cfg = path.join(dir, "config.json");
    fs.writeFileSync(cfg, JSON.stringify({ timezone: TZ, internalGroups: ["999"] }));
    const s = loadSettings({ ZALO_DB: dbFile, ZALO_CONFIG: cfg, MCP_HIDE_GROUPS: "222, 333", MCP_TOKEN: TOKEN });
    assert.deepEqual(s.hiddenGroups.sort(), ["222", "333", "999"]);
    assert.equal(s.host, "127.0.0.1");
    assert.deepEqual(loadSettings({ ZALO_CONFIG: cfg, MCP_SHOW_INTERNAL: "1" }).hiddenGroups, []);
  });
});

describe("HTTP + MCP client thật", () => {
  let httpServer;
  let base;
  before(async () => {
    httpServer = createHttpServer(store, { token: TOKEN, log: () => {}, pollMs: 50 });
    await new Promise((r) => httpServer.listen(0, "127.0.0.1", r));
    base = `http://127.0.0.1:${httpServer.address().port}`;
  });
  after(() => new Promise((r) => httpServer.close(r)));

  const connect = async (token = TOKEN) => {
    const client = new Client({ name: "test", version: "0" });
    await client.connect(
      new StreamableHTTPClientTransport(new URL(`${base}/mcp`), {
        requestInit: { headers: { authorization: `Bearer ${token}` } },
      })
    );
    return client;
  };

  test("thiếu hoặc sai token -> 401", async () => {
    const r = await fetch(`${base}/mcp`, { method: "POST", body: "{}" });
    assert.equal(r.status, 401);
    await assert.rejects(connect("sai-token-sai-token-sai"));
  });

  test("health không cần token", async () => assert.equal((await fetch(`${base}/health`)).status, 200));

  test("liệt kê tool và gọi list_groups, get_messages", async () => {
    const client = await connect();
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map((t) => t.name).sort(), ["get_messages", "get_new_messages", "list_groups", "search_messages"]);
    const g = await client.callTool({ name: "list_groups", arguments: {} });
    assert.deepEqual(g.structuredContent.groups.map((x) => x.id).sort(), ["111", "222"]);
    const bad = await client.callTool({ name: "get_messages", arguments: { group: "999" } });
    assert.equal(bad.isError, true);
    await client.close();
  });

  test("get_new_messages long-poll nhận tin ghi trong lúc chờ", async () => {
    const client = await connect();
    const first = await client.callTool({ name: "get_new_messages", arguments: {} });
    const cursor = first.structuredContent.cursor;
    setTimeout(() => add(writer, "111", "tin realtime"), 150);
    const t = Date.now();
    const r = await client.callTool({ name: "get_new_messages", arguments: { cursor, wait_seconds: 5 } });
    assert.deepEqual(r.structuredContent.messages.map((m) => m.text), ["tin realtime"]);
    assert.ok(Date.now() - t < 4000);
    await client.close();
  });
});
