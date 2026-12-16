// MCP server (POC) cho log tin nhắn Zalo. CHỈ ĐỌC zalo-logs.db của zalo-logger, không đụng Zalo.
//   node src/server.js           -> Streamable HTTP tại http://MCP_HOST:MCP_PORT/mcp (cần MCP_TOKEN)
//   node src/server.js --stdio   -> stdio (cho client chạy cùng máy, không cần token)
// Biến môi trường (đặt trong ~/.config/zalo-mcp.env khi chạy bằng systemd):
//   MCP_TOKEN        token Bearer, bắt buộc với HTTP (tạo: openssl rand -hex 32)
//   MCP_HOST         mặc định 127.0.0.1 (ra Internet qua Tailscale Funnel, đừng đổi thành 0.0.0.0)
//   MCP_PORT         mặc định 8787
//   ZALO_DB          mặc định ../zalo-logger/data/zalo-logs.db
//   ZALO_CONFIG      mặc định ../zalo-logger/config/config.json (chỉ đọc timezone, internalGroups)
//   ZALO_MEDIA_DIR   mặc định ../zalo-logger/exports/media (tệp logger đã tải, cấp qua get_attachment)
//   MCP_PUBLIC_URL   địa chỉ công khai để tạo link tải tệp, vd https://<máy>.<tailnet>.ts.net
//                    (bỏ trống: lấy theo header Host của request)
//   MCP_OAUTH_PASSWORD  mật khẩu nhập khi Claude kết nối qua OAuth (mặc định: chính MCP_TOKEN)
//   MCP_HIDE_GROUPS  thêm ID nhóm cần ẩn, cách nhau dấu phẩy
//   MCP_SHOW_INTERNAL=1  không ẩn nhóm nội bộ (internalGroups)
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { makeLinker, sendFile, verifyLink } from "./files.js";
import { createOAuth } from "./oauth.js";
import { openStore } from "./store.js";
import { buildServer } from "./tools.js";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const MAX_BODY = 1 << 20;

/** Ẩn nhóm nội bộ (internalGroups trong config logger) + MCP_HIDE_GROUPS. */
export function loadSettings(env = process.env) {
  const dbFile = path.resolve(ROOT, env.ZALO_DB || "../zalo-logger/data/zalo-logs.db");
  const configFile = path.resolve(ROOT, env.ZALO_CONFIG || "../zalo-logger/config/config.json");
  let cfg = {};
  try {
    cfg = JSON.parse(fs.readFileSync(configFile, "utf8"));
  } catch (e) {
    if (e.code !== "ENOENT") throw new Error(`Không đọc được ${configFile}: ${e.message}`);
  }
  const hidden = new Set(
    String(env.MCP_HIDE_GROUPS || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
  );
  if (env.MCP_SHOW_INTERNAL !== "1") for (const id of cfg.internalGroups ?? []) hidden.add(String(id));
  return {
    dbFile,
    mediaDir: path.resolve(ROOT, env.ZALO_MEDIA_DIR || "../zalo-logger/exports/media"),
    publicUrl: (env.MCP_PUBLIC_URL || "").trim(),
    timezone: cfg.timezone || "Asia/Ho_Chi_Minh",
    hiddenGroups: [...hidden],
    host: env.MCP_HOST || "127.0.0.1",
    port: Number(env.MCP_PORT) || 8787,
    token: (env.MCP_TOKEN || "").trim(),
    oauthPassword: (env.MCP_OAUTH_PASSWORD || "").trim(),
  };
}

function tokenOk(header, token, oauth) {
  const m = /^Bearer\s+(.+)$/i.exec(header || "");
  if (!m) return false;
  if (oauth?.accessOk(m[1].trim())) return true;
  const a = crypto.createHash("sha256").update(m[1].trim()).digest();
  const b = crypto.createHash("sha256").update(token).digest();
  return crypto.timingSafeEqual(a, b);
}

function send(res, code, obj, headers = {}) {
  res.writeHead(code, { "content-type": "application/json", ...headers });
  res.end(JSON.stringify(obj));
}

const rpcError = (message) => ({ jsonrpc: "2.0", error: { code: -32000, message }, id: null });

function readJson(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (c) => {
      size += c.length;
      if (size > MAX_BODY) {
        reject(Object.assign(new Error("Body quá lớn"), { status: 413 }));
        req.destroy();
      } else chunks.push(c);
    });
    req.on("end", () => {
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")));
      } catch {
        reject(Object.assign(new Error("JSON không hợp lệ"), { status: 400 }));
      }
    });
    req.on("error", reject);
  });
}

/** HTTP server không giữ phiên: mỗi POST /mcp một McpServer + transport mới. */
/** Địa chỉ công khai cho link tải: MCP_PUBLIC_URL, hoặc theo Host của request (Funnel giữ nguyên Host). */
function baseUrlOf(req, publicUrl) {
  if (publicUrl) return publicUrl;
  const host = String(req.headers["x-forwarded-host"] || req.headers.host || "").split(",")[0].trim();
  if (!/^[a-z0-9.-]+(:\d+)?$/i.test(host)) return null;
  const local = /^(127\.0\.0\.1|localhost)(:|$)/.test(host);
  return `${local ? "http" : "https"}://${host}`;
}

export function createHttpServer(store, { token, log = console.error, pollMs, publicUrl = "", oauthPassword = "" } = {}) {
  if (!token || token.length < 16) throw new Error("Thiếu MCP_TOKEN (ít nhất 16 ký tự; tạo bằng: openssl rand -hex 32)");
  const oauth = createOAuth({ secret: token, password: oauthPassword || token, log });
  return http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://x");
    const base = baseUrlOf(req, publicUrl);
    try {
      if (base && (await oauth.handle(req, res, url, base))) return;
    } catch (e) {
      log(`Lỗi OAuth: ${e.message}`);
      if (!res.headersSent) return send(res, 500, { error: "server_error" });
      return;
    }
    if (url.pathname === "/health") return send(res, 200, { ok: true });
    if (url.pathname.startsWith("/files/")) {
      if (req.method !== "GET") return send(res, 405, { error: "method not allowed" }, { allow: "GET" });
      const ok = verifyLink(url, token);
      if (!ok) return send(res, 403, { error: "Link không hợp lệ hoặc đã hết hạn: gọi lại get_attachment" });
      try {
        const att = store.getAttachment({ group: ok.groupId, msgId: ok.msgId });
        if (!att.file) return send(res, 404, { error: `Không có tệp (${att.status})` });
        log(`file ${ok.groupId}/${ok.msgId} ${att.size}B`);
        return sendFile(res, att);
      } catch (e) {
        return send(res, 404, { error: e.message });
      }
    }
    if (url.pathname !== "/mcp") return send(res, 404, { error: "not found" });
    if (!tokenOk(req.headers.authorization, token, oauth)) {
      if (req.headers.authorization) log(`401 ${req.method} ${url.pathname} từ ${req.headers["x-forwarded-for"] || req.socket.remoteAddress}`);
      const wa = base ? `Bearer resource_metadata="${oauth.resourceMetadataUrl(base)}"` : "Bearer";
      return send(res, 401, rpcError("Unauthorized"), { "www-authenticate": wa });
    }
    if (req.method !== "POST") return send(res, 405, rpcError("Method not allowed (server không giữ phiên)"), { allow: "POST" });

    let body;
    try {
      body = await readJson(req);
    } catch (e) {
      return send(res, e.status || 400, rpcError(e.message));
    }
    const linker = makeLinker({ token, baseUrl: base });
    const server = buildServer(store, { pollMs, linker });
    const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
    res.on("close", () => {
      transport.close().catch(() => {});
      server.close().catch(() => {});
    });
    try {
      await server.connect(transport);
      await transport.handleRequest(req, res, body);
      const calls = (Array.isArray(body) ? body : [body]).filter((m) => m?.method === "tools/call");
      for (const c of calls) log(`tool ${c.params?.name} ${JSON.stringify(c.params?.arguments ?? {}).slice(0, 200)}`);
    } catch (e) {
      log(`Lỗi xử lý request: ${e.message}`);
      if (!res.headersSent) send(res, 500, rpcError("Internal error"));
    }
  });
}

async function main() {
  const s = loadSettings();
  const store = openStore(s);
  if (process.argv.includes("--stdio")) {
    await buildServer(store, { linker: makeLinker({ token: s.token, baseUrl: s.publicUrl }) }).connect(new StdioServerTransport());
    console.error(`zalo-mcp (stdio) đọc ${s.dbFile}`);
    return;
  }
  const httpServer = createHttpServer(store, { token: s.token, publicUrl: s.publicUrl, oauthPassword: s.oauthPassword });
  httpServer.listen(s.port, s.host, () => {
    console.error(`zalo-mcp nghe http://${s.host}:${s.port}/mcp, đọc ${s.dbFile} (chỉ đọc), ẩn ${s.hiddenGroups.length} nhóm`);
  });
  const stop = () => httpServer.close(() => (store.close(), process.exit(0)));
  process.on("SIGTERM", stop);
  process.on("SIGINT", stop);
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((e) => {
    console.error(`zalo-mcp: ${e.message}`);
    process.exit(1);
  });
}
