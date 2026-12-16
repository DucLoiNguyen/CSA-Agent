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
const mediaDir = path.join(dir, "media");
// PNG 1x1 hợp lệ
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

function makeDb() {
  const db = new Database(dbFile);
  db.pragma("journal_mode = WAL");
  db.exec(`
    CREATE TABLE groups (group_id TEXT PRIMARY KEY, name TEXT NOT NULL, updated_at INTEGER NOT NULL);
    CREATE TABLE messages (group_id TEXT NOT NULL, msg_id TEXT NOT NULL, sender_id TEXT, sender_name TEXT,
      msg_type TEXT, content_json TEXT, ts INTEGER NOT NULL, recalled INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY (group_id, msg_id));
    CREATE TABLE media (group_id TEXT NOT NULL, msg_id TEXT NOT NULL, rel_path TEXT, status TEXT NOT NULL,
      size INTEGER, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, updated_at INTEGER NOT NULL,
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

function media(db, group, msgId, relPath, status, content) {
  if (content) {
    fs.mkdirSync(path.dirname(path.join(mediaDir, relPath)), { recursive: true });
    fs.writeFileSync(path.join(mediaDir, relPath), content);
  }
  db.prepare("INSERT INTO media VALUES (?, ?, ?, ?, ?, NULL, 0, 0)").run(group, msgId, relPath, status, content?.length ?? null);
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
  add(writer, "111", { title: "baocao.pdf", href: "https://x" }, { type: "share.file" }); // m7
  add(writer, "111", { title: "", href: "https://x/a.png" }, { type: "chat.photo" }); // m8
  add(writer, "222", { title: "chua-tai.docx", href: "https://x" }, { type: "share.file" }); // m9
  add(writer, "999", { title: "noibo.pdf", href: "https://x" }, { type: "share.file" }); // m10
  add(writer, "222", { title: "da-xoa.pdf", href: "https://x" }, { type: "share.file" }); // m11
  media(writer, "111", "m7", "2026-12-14/KH/080600_baocao.pdf", "ok", Buffer.from("%PDF-1.4 giả"));
  media(writer, "111", "m8", "2026-12-14/KH/080700_anh.png", "ok", PNG);
  media(writer, "999", "m10", "2026-12-14/NB/080900_noibo.pdf", "ok", Buffer.from("bí mật"));
  media(writer, "222", "m11", "2026-12-14/PC/081000_da-xoa.pdf", "ok", null);
  store = openStore({ dbFile, mediaDir, timezone: TZ, hiddenGroups: ["999"] });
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
    assert.equal(gs.find((g) => g.id === "111").message_count, 5);
  });

  test("get_messages: phân trang, bỏ chat.undo, tin thu hồi bị che", () => {
    const p1 = store.getMessages({ group: "111", from: "2026-12-14", to: "2026-12-14", limit: 2, now: T0 + 3600_000 });
    assert.equal(p1.messages.length, 2);
    assert.ok(p1.nextCursor);
    const p2 = store.getMessages({ group: "111", from: "2026-12-14", to: "2026-12-14", limit: 2, cursor: p1.nextCursor });
    assert.deepEqual(p2.messages.map((m) => m.text), ["[Tin nhắn đã thu hồi]", "[Tập tin: baocao.pdf]"]);
    assert.equal(p2.messages[1].file_name, "baocao.pdf");
    assert.deepEqual(p2.messages[1].attachment, { name: "baocao.pdf", size: Buffer.byteLength("%PDF-1.4 giả"), status: "ok" });
    assert.ok(p2.nextCursor);
    const p3 = store.getMessages({ group: "111", from: "2026-12-14", to: "2026-12-14", limit: 2, cursor: p2.nextCursor });
    assert.deepEqual(p3.messages[0].attachment, { name: "anh.png", size: PNG.length, status: "ok" });
    assert.equal(p3.nextCursor, null);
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

describe("tệp đính kèm", () => {
  test("ok: có đường dẫn trong thư mục media, đúng mime", () => {
    const a = store.getAttachment({ group: "111", msgId: "m7" });
    assert.equal(a.status, "ok");
    assert.equal(a.mime, "application/pdf");
    assert.ok(a.file.startsWith(mediaDir));
  });
  test("chưa tải -> pending; tệp đã mất -> missing; không lộ nhóm ẩn", () => {
    assert.equal(store.getAttachment({ group: "222", msgId: "m9" }).status, "pending");
    assert.equal(store.getAttachment({ group: "222", msgId: "m9" }).file, null);
    assert.equal(store.getAttachment({ group: "222", msgId: "m11" }).status, "missing");
    assert.throws(() => store.getAttachment({ group: "999", msgId: "m10" }), /Không tìm thấy nhóm/);
    assert.throws(() => store.getAttachment({ group: "111", msgId: "m1" }), /không có tệp/);
  });
  test("chặn rel_path thoát khỏi thư mục media", () => {
    writer.prepare("UPDATE media SET rel_path = '../zalo-logs.db' WHERE msg_id = 'm7'").run();
    assert.throws(() => store.getAttachment({ group: "111", msgId: "m7" }), /không hợp lệ/);
    writer.prepare("UPDATE media SET rel_path = '2026-12-14/KH/080600_baocao.pdf' WHERE msg_id = 'm7'").run();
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
    assert.deepEqual(tools.map((t) => t.name).sort(), [
      "get_attachment", "get_messages", "get_new_messages", "list_groups", "search_messages",
    ]);
    const g = await client.callTool({ name: "list_groups", arguments: {} });
    assert.deepEqual(g.structuredContent.groups.map((x) => x.id).sort(), ["111", "222"]);
    const bad = await client.callTool({ name: "get_messages", arguments: { group: "999" } });
    assert.equal(bad.isError, true);
    await client.close();
  });

  test("get_attachment: ảnh trả kèm nội dung, link tải dùng được, link sửa/hết hạn bị chặn", async () => {
    const client = await connect();
    const img = await client.callTool({ name: "get_attachment", arguments: { group: "111", msg_id: "m8" } });
    assert.equal(img.content[1].type, "image");
    assert.equal(img.content[1].mimeType, "image/png");
    const pdf = await client.callTool({ name: "get_attachment", arguments: { group: "111", msg_id: "m7" } });
    assert.equal(pdf.content.length, 1);
    const url = pdf.structuredContent.download_url;
    assert.ok(url.startsWith(`${base}/files/111/m7?`));
    const r = await fetch(url);
    assert.equal(r.status, 200);
    assert.equal(await r.text(), "%PDF-1.4 giả");
    assert.match(r.headers.get("content-disposition"), /filename\*=UTF-8''baocao\.pdf/);
    assert.equal((await fetch(url.replace("/m7?", "/m8?"))).status, 403);
    assert.equal((await fetch(url.replace(/exp=\d+/, "exp=1"))).status, 403);
    assert.equal((await fetch(`${base}/files/111/m7`)).status, 403);
    const pend = await client.callTool({ name: "get_attachment", arguments: { group: "222", msg_id: "m9" } });
    assert.equal(pend.structuredContent.download_url, null);
    assert.match(pend.structuredContent.note, /chưa tải/);
    await client.close();
  });

  test("OAuth: metadata, đăng ký, duyệt bằng mật khẩu, PKCE, token dùng được với MCP, refresh", async () => {
    const crypto = await import("node:crypto");
    const r401 = await fetch(`${base}/mcp`, { method: "POST", body: "{}" });
    assert.match(r401.headers.get("www-authenticate"), /resource_metadata="http:\/\/127\.0\.0\.1:\d+\/\.well-known\/oauth-protected-resource"/);
    const prm = await (await fetch(`${base}/.well-known/oauth-protected-resource`)).json();
    assert.equal(prm.resource, `${base}/mcp`);
    const asm = await (await fetch(`${base}/.well-known/oauth-authorization-server`)).json();
    assert.deepEqual(asm.code_challenge_methods_supported, ["S256"]);

    const bad = await fetch(asm.registration_endpoint, { method: "POST", body: JSON.stringify({ redirect_uris: ["https://evil.example/cb"] }) });
    assert.equal(bad.status, 400);
    const cb = "https://claude.ai/api/mcp/auth_callback";
    const reg = await (await fetch(asm.registration_endpoint, {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ client_name: "Claude", redirect_uris: [cb] }),
    })).json();

    const verifier = crypto.randomBytes(32).toString("base64url");
    const challenge = crypto.createHash("sha256").update(verifier).digest("base64url");
    const q = new URLSearchParams({ response_type: "code", client_id: reg.client_id, redirect_uri: cb, state: "st1",
      code_challenge: challenge, code_challenge_method: "S256", scope: "zalo:read" });
    const form = await fetch(`${asm.authorization_endpoint}?${q}`);
    assert.equal(form.status, 200);
    assert.match(await form.text(), /Mật khẩu truy cập/);
    const evil = await fetch(`${asm.authorization_endpoint}?${new URLSearchParams({ ...Object.fromEntries(q), redirect_uri: "http://localhost:9/x" })}`);
    assert.equal(evil.status, 400);

    const post = (pw) => fetch(asm.authorization_endpoint, { method: "POST", redirect: "manual",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ ...Object.fromEntries(q), password: pw }) });
    assert.equal((await post("sai")).status, 401);
    const ok = await post(TOKEN);
    assert.equal(ok.status, 302);
    const loc = new URL(ok.headers.get("location"));
    assert.equal(`${loc.origin}${loc.pathname}`, cb);
    assert.equal(loc.searchParams.get("state"), "st1");
    const code = loc.searchParams.get("code");

    const tok = (params) => fetch(asm.token_endpoint, { method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" }, body: new URLSearchParams(params) });
    const wrong = await tok({ grant_type: "authorization_code", code, redirect_uri: cb, client_id: reg.client_id, code_verifier: "x".repeat(43) });
    assert.equal((await wrong.json()).error, "invalid_grant");
    const t1 = await (await tok({ grant_type: "authorization_code", code, redirect_uri: cb, client_id: reg.client_id, code_verifier: verifier })).json();
    assert.ok(t1.access_token && t1.refresh_token);
    const again = await tok({ grant_type: "authorization_code", code, redirect_uri: cb, client_id: reg.client_id, code_verifier: verifier });
    assert.equal((await again.json()).error, "invalid_grant");

    const client = await connect(t1.access_token);
    assert.equal((await client.callTool({ name: "list_groups", arguments: {} })).structuredContent.groups.length, 2);
    await client.close();

    const t2 = await (await tok({ grant_type: "refresh_token", refresh_token: t1.refresh_token, client_id: reg.client_id })).json();
    assert.ok(t2.access_token);
    await assert.rejects(connect(t1.refresh_token)); // refresh token không dùng làm access token được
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
