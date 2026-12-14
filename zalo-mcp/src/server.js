// MCP server (POC) cho log tin nhắn Zalo. CHỈ ĐỌC zalo-logs.db của zalo-logger, không đụng Zalo.
//   node src/server.js           -> Streamable HTTP tại http://MCP_HOST:MCP_PORT/mcp (cần MCP_TOKEN)
//   node src/server.js --stdio   -> stdio (cho client chạy cùng máy, không cần token)
// Biến môi trường (đặt trong ~/.config/zalo-mcp.env khi chạy bằng systemd):
//   MCP_TOKEN        token Bearer, bắt buộc với HTTP (tạo: openssl rand -hex 32)
//   MCP_HOST         mặc định 127.0.0.1 (ra Internet qua Tailscale Funnel, đừng đổi thành 0.0.0.0)
//   MCP_PORT         mặc định 8787
//   ZALO_DB          mặc định ../zalo-logger/data/zalo-logs.db
//   ZALO_CONFIG      mặc định ../zalo-logger/config/config.json (chỉ đọc timezone, internalGroups)
//   MCP_HIDE_GROUPS  thêm ID nhóm cần ẩn, cách nhau dấu phẩy
//   MCP_SHOW_INTERNAL=1  không ẩn nhóm nội bộ (internalGroups)
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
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
    timezone: cfg.timezone || "Asia/Ho_Chi_Minh",
    hiddenGroups: [...hidden],
    host: env.MCP_HOST || "127.0.0.1",
    port: Number(env.MCP_PORT) || 8787,
    token: (env.MCP_TOKEN || "").trim(),
  };
}

function tokenOk(header, token) {
  const m = /^Bearer\s+(.+)$/i.exec(header || "");
  if (!m) return false;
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
export function createHttpServer(store, { token, log = console.error, pollMs } = {}) {
  if (!token || token.length < 16) throw new Error("Thiếu MCP_TOKEN (ít nhất 16 ký tự; tạo bằng: openssl rand -hex 32)");
  return http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://x");
    if (url.pathname === "/health") return send(res, 200, { ok: true });
    if (url.pathname !== "/mcp") return send(res, 404, { error: "not found" });
    if (!tokenOk(req.headers.authorization, token)) {
      log(`401 ${req.method} ${url.pathname} từ ${req.headers["x-forwarded-for"] || req.socket.remoteAddress}`);
      return send(res, 401, rpcError("Unauthorized"), { "www-authenticate": "Bearer" });
    }
    if (req.method !== "POST") return send(res, 405, rpcError("Method not allowed (server không giữ phiên)"), { allow: "POST" });

    let body;
    try {
      body = await readJson(req);
    } catch (e) {
      return send(res, e.status || 400, rpcError(e.message));
    }
    const server = buildServer(store, { pollMs });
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
    await buildServer(store).connect(new StdioServerTransport());
    console.error(`zalo-mcp (stdio) đọc ${s.dbFile}`);
    return;
  }
  const httpServer = createHttpServer(store, { token: s.token });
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
