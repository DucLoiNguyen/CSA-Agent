// Test nhanh bằng dữ liệu giả, không cần mạng/Zalo: ghi SQLite tạm rồi chạy export-hermes và kiểm tra JSONL.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "zalo-selftest-"));
// Dự án đọc đường dẫn từ vị trí mã nguồn, nên chạy trên bản sao trong thư mục tạm để không đụng data/ thật.
fs.cpSync(path.join(root, "src"), path.join(tmp, "src"), { recursive: true });
fs.symlinkSync(path.join(root, "node_modules"), path.join(tmp, "node_modules"));
fs.copyFileSync(path.join(root, "package.json"), path.join(tmp, "package.json"));
fs.mkdirSync(path.join(tmp, "config"));
fs.writeFileSync(path.join(tmp, "config", "config.json"), JSON.stringify({ groups: ["g1"] }));

const { openDb } = await import(path.join(tmp, "src", "db.js"));
const db = openDb();
db.upsertGroup("g1", "Nhóm thử");
const base = { groupId: "g1", senderId: "u1", senderName: "Khách A", msgType: "webchat" };
assert.equal(db.insertMessage({ ...base, msgId: "m1", ts: 1790000000000, content: "Tạo tài khoản giúp em" }), 1);
assert.equal(db.insertMessage({ ...base, msgId: "m1", ts: 1790000000000, content: "Tạo tài khoản giúp em" }), 0, "trùng msgId phải bị bỏ");
db.close();

const run = () => spawnSync(process.execPath, [path.join(tmp, "src", "exportHermes.js"), "--quiet"], { cwd: tmp, encoding: "utf8" });
const r1 = run();
assert.equal(r1.status, 0, r1.stderr);
const file = path.join(tmp, "data", "hermes-history", "g1.jsonl");
const lines = fs.readFileSync(file, "utf8").trim().split("\n").map((l) => JSON.parse(l));
assert.equal(lines.length, 1);
assert.equal(lines[0].message_id, "m1");
assert.equal(run().status, 0);
assert.equal(fs.readFileSync(file, "utf8").trim().split("\n").length, 1, "chạy lại không được ghi trùng");
// báo cáo Excel theo ngày (ts 1790000000000 = 21/09/2026 giờ Việt Nam)
const ex = spawnSync(process.execPath, [path.join(tmp, "src", "export.js"), "--date", "2026-09-21"], { cwd: tmp, encoding: "utf8" });
assert.equal(ex.status, 0, ex.stderr + ex.stdout);
assert.ok(fs.readdirSync(path.join(tmp, "exports")).some((f) => f.endsWith(".xlsx")), "phải có file xlsx");
// phân loại lỗi đăng nhập: lỗi mạng thì systemd chạy lại, phiên hỏng thì thoát mã 3 (không chạy lại)
const { isNetworkError, SESSION_EXIT } = await import(path.join(root, "src", "loginError.js"));
assert.equal(SESSION_EXIT, 3);
assert.ok(isNetworkError(Object.assign(new Error("fetch failed"), { cause: { code: "UND_ERR_CONNECT_TIMEOUT" } })));
assert.ok(isNetworkError({ message: "x", cause: new Error("connect ETIMEDOUT 1.2.3.4:443") }));
assert.ok(!isNetworkError(new Error("Đăng nhập thất bại: cookie không hợp lệ")));
assert.ok(!isNetworkError(undefined));
fs.rmSync(tmp, { recursive: true, force: true });
console.log("selftest OK");
