// OAuth 2.1 tối giản để connector tuỳ chỉnh của Claude (claude.ai, Desktop, Claude Code) kết nối được.
// Không lưu trạng thái: client_id, mã cấp quyền, access/refresh token đều là chuỗi ký HMAC bằng khoá suy từ MCP_TOKEN
// (đổi MCP_TOKEN = thu hồi mọi kết nối OAuth). Người duyệt nhập MCP_OAUTH_PASSWORD (mặc định chính MCP_TOKEN).
// Luồng: 401 + resource_metadata -> metadata -> /register (DCR) -> /authorize (trang nhập mật khẩu, PKCE S256)
//        -> /token (authorization_code, refresh_token).
import crypto from "node:crypto";

export const SCOPE = "zalo:read";
const CODE_TTL = 300;
const ACCESS_TTL = 3600;
const REFRESH_TTL = 30 * 86400;
const MAX_FORM = 64 * 1024;

const b64 = (b) => Buffer.from(b).toString("base64url");
const sha256 = (s) => crypto.createHash("sha256").update(s).digest();
const nowSec = () => Math.floor(Date.now() / 1000);

function safeEqual(a, b) {
  const x = sha256(String(a));
  const y = sha256(String(b));
  return crypto.timingSafeEqual(x, y);
}

export function makeSigner(secret) {
  const key = sha256(`zalo-mcp/oauth:${secret}`);
  const mac = (s) => crypto.createHmac("sha256", key).update(s).digest("base64url");
  return {
    sign(obj) {
      const body = b64(JSON.stringify(obj));
      return `${body}.${mac(body)}`;
    },
    /** Trả payload nếu chữ ký đúng, đúng loại và chưa hết hạn; ngược lại null. */
    verify(tok, type) {
      const [body, sig, extra] = String(tok ?? "").split(".");
      if (!body || !sig || extra !== undefined) return null;
      const want = Buffer.from(mac(body));
      const got = Buffer.from(sig);
      if (got.length !== want.length || !crypto.timingSafeEqual(got, want)) return null;
      try {
        const p = JSON.parse(Buffer.from(body, "base64url").toString("utf8"));
        if (p.t !== type || !(p.exp > nowSec())) return null;
        return p;
      } catch {
        return null;
      }
    },
  };
}

/** Redirect hợp lệ: callback của Claude (web/Desktop/mobile) hoặc loopback (Claude Code, mcp-remote), mọi cổng. */
export function redirectAllowed(uri) {
  let u;
  try {
    u = new URL(uri);
  } catch {
    return false;
  }
  if (u.hash) return false;
  if (u.protocol === "https:" && ["claude.ai", "claude.com"].includes(u.hostname) && u.pathname === "/api/mcp/auth_callback") return true;
  return u.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
}

/** So redirect_uri với danh sách đã đăng ký; loopback bỏ qua cổng (RFC 8252 7.3). */
function redirectMatches(uri, registered) {
  if (registered.includes(uri)) return true;
  let u;
  try {
    u = new URL(uri);
  } catch {
    return false;
  }
  if (u.protocol !== "http:") return false;
  return registered.some((r) => {
    try {
      const v = new URL(r);
      return v.protocol === "http:" && v.hostname === u.hostname && v.pathname === u.pathname && v.search === u.search;
    } catch {
      return false;
    }
  });
}

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function readBody(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (c) => {
      size += c.length;
      if (size > MAX_FORM) {
        reject(new Error("Body quá lớn"));
        req.destroy();
      } else chunks.push(c);
    });
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

function json(res, code, obj, headers = {}) {
  res.writeHead(code, { "content-type": "application/json", "cache-control": "no-store", ...headers });
  res.end(JSON.stringify(obj));
}
const oauthError = (res, code, error, description) => json(res, code, { error, error_description: description });

function page(res, code, html) {
  res.writeHead(code, {
    "content-type": "text/html; charset=utf-8",
    "cache-control": "no-store",
    "x-frame-options": "DENY",
    "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'",
  });
  res.end(`<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Zalo logs MCP</title><style>body{font-family:system-ui,sans-serif;max-width:420px;margin:48px auto;padding:0 16px;color:#222}
input[type=password]{width:100%;padding:8px;margin:8px 0 16px;box-sizing:border-box}button{padding:8px 16px}
.err{color:#b00020}.muted{color:#666;font-size:14px}code{background:#f2f2f2;padding:1px 4px}</style></head><body>${html}</body></html>`);
}

/**
 * Tạo bộ xử lý OAuth. handle(req, res, url, baseUrl) trả true nếu đã xử lý request.
 * @param {object} o
 * @param {string} o.secret    MCP_TOKEN (khoá ký)
 * @param {string} o.password  mật khẩu nhập ở trang duyệt
 */
export function createOAuth({ secret, password, log = () => {} }) {
  const s = makeSigner(secret);
  const usedCodes = new Map(); // chống dùng lại mã trong 5 phút (bộ nhớ trong tiến trình là đủ cho 1 server)
  const sweep = () => {
    const t = nowSec();
    for (const [k, exp] of usedCodes) if (exp <= t) usedCodes.delete(k);
  };

  const metaResource = (base) => ({
    resource: `${base}/mcp`,
    authorization_servers: [base],
    scopes_supported: [SCOPE],
    bearer_methods_supported: ["header"],
    resource_name: "Zalo logs (chỉ đọc)",
  });
  const metaServer = (base) => ({
    issuer: base,
    authorization_endpoint: `${base}/authorize`,
    token_endpoint: `${base}/token`,
    registration_endpoint: `${base}/register`,
    response_types_supported: ["code"],
    grant_types_supported: ["authorization_code", "refresh_token"],
    code_challenge_methods_supported: ["S256"],
    token_endpoint_auth_methods_supported: ["none"],
    scopes_supported: [SCOPE],
  });

  function clientOf(clientId) {
    const c = s.verify(clientId, "client");
    return c && Array.isArray(c.r) ? c : null;
  }

  function issueTokens(clientId) {
    const t = nowSec();
    return {
      access_token: s.sign({ t: "access", c: clientId.slice(0, 16), exp: t + ACCESS_TTL }),
      token_type: "Bearer",
      expires_in: ACCESS_TTL,
      refresh_token: s.sign({ t: "refresh", c: clientId, j: b64(crypto.randomBytes(9)), exp: t + REFRESH_TTL }),
      scope: SCOPE,
    };
  }

  function authorizeForm(res, p, client, error = "") {
    const host = new URL(p.redirect_uri).host;
    const hidden = ["client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method", "scope", "resource"]
      .map((k) => `<input type="hidden" name="${k}" value="${esc(p[k])}">`)
      .join("");
    page(res, error ? 401 : 200, `<h2>Cho phép truy cập log Zalo</h2>
<p><b>${esc(client.n || "Ứng dụng")}</b> muốn đọc tin nhắn các nhóm Zalo (chỉ đọc).</p>
<p class="muted">Sau khi duyệt sẽ quay về: <code>${esc(host)}</code>. Chỉ duyệt nếu bạn vừa bấm kết nối từ Claude.</p>
${error ? `<p class="err">${esc(error)}</p>` : ""}
<form method="post" action="/authorize">${hidden}
<label>Mật khẩu truy cập<input type="password" name="password" autofocus required></label>
<button type="submit">Cho phép</button></form>`);
  }

  /** Kiểm tra tham số /authorize chung cho GET và POST. Trả { p, client } hoặc gửi lỗi và trả null. */
  function checkAuthorize(res, p) {
    const client = clientOf(p.client_id);
    if (!client) {
      page(res, 400, "<h2>Lỗi</h2><p>client_id không hợp lệ. Hãy kết nối lại từ Claude.</p>");
      return null;
    }
    if (!p.redirect_uri || !redirectMatches(p.redirect_uri, client.r) || !redirectAllowed(p.redirect_uri)) {
      page(res, 400, "<h2>Lỗi</h2><p>redirect_uri không khớp với client.</p>");
      return null;
    }
    const back = (error, desc) => {
      const u = new URL(p.redirect_uri);
      u.searchParams.set("error", error);
      u.searchParams.set("error_description", desc);
      if (p.state) u.searchParams.set("state", p.state);
      res.writeHead(302, { location: u.toString() });
      res.end();
      return null;
    };
    if ((p.response_type ?? "code") !== "code") return back("unsupported_response_type", "chỉ hỗ trợ code");
    if (!p.code_challenge || p.code_challenge_method !== "S256") return back("invalid_request", "cần PKCE S256");
    return { p, client };
  }

  async function handle(req, res, url, base) {
    const path = url.pathname;
    if (req.method === "GET" && (path === "/.well-known/oauth-protected-resource" || path === "/.well-known/oauth-protected-resource/mcp")) {
      json(res, 200, metaResource(base));
      return true;
    }
    if (req.method === "GET" && (path === "/.well-known/oauth-authorization-server" || path === "/.well-known/openid-configuration")) {
      json(res, 200, metaServer(base));
      return true;
    }

    if (path === "/register") {
      if (req.method !== "POST") return json(res, 405, { error: "method not allowed" }), true;
      let body;
      try {
        body = JSON.parse(await readBody(req));
      } catch {
        oauthError(res, 400, "invalid_client_metadata", "JSON không hợp lệ");
        return true;
      }
      const uris = Array.isArray(body.redirect_uris) ? body.redirect_uris.map(String) : [];
      if (!uris.length || uris.length > 10 || !uris.every(redirectAllowed)) {
        oauthError(res, 400, "invalid_redirect_uri", "Chỉ nhận callback của Claude hoặc loopback");
        return true;
      }
      const name = String(body.client_name ?? "").slice(0, 80);
      const clientId = s.sign({ t: "client", r: uris, n: name, exp: nowSec() + 10 * 365 * 86400 });
      log(`oauth register ${name || "(không tên)"} ${uris.map((u) => new URL(u).host).join(",")}`);
      json(res, 201, {
        client_id: clientId,
        client_id_issued_at: nowSec(),
        client_name: name || undefined,
        redirect_uris: uris,
        grant_types: ["authorization_code", "refresh_token"],
        response_types: ["code"],
        token_endpoint_auth_method: "none",
        scope: SCOPE,
      });
      return true;
    }

    if (path === "/authorize") {
      if (req.method === "GET") {
        const ok = checkAuthorize(res, Object.fromEntries(url.searchParams));
        if (ok) authorizeForm(res, ok.p, ok.client);
        return true;
      }
      if (req.method === "POST") {
        let p;
        try {
          p = Object.fromEntries(new URLSearchParams(await readBody(req)));
        } catch {
          page(res, 400, "<h2>Lỗi</h2><p>Dữ liệu không hợp lệ.</p>");
          return true;
        }
        p.response_type = "code";
        const ok = checkAuthorize(res, p);
        if (!ok) return true;
        if (!safeEqual(p.password ?? "", password)) {
          log(`oauth sai mật khẩu từ ${req.headers["x-forwarded-for"] || req.socket.remoteAddress}`);
          await new Promise((r) => setTimeout(r, 1000)); // làm chậm dò mật khẩu
          authorizeForm(res, p, ok.client, "Sai mật khẩu.");
          return true;
        }
        const code = s.sign({
          t: "code", c: p.client_id, r: p.redirect_uri, ch: p.code_challenge,
          j: b64(crypto.randomBytes(9)), exp: nowSec() + CODE_TTL,
        });
        const u = new URL(p.redirect_uri);
        u.searchParams.set("code", code);
        if (p.state) u.searchParams.set("state", p.state);
        log(`oauth cấp quyền cho ${ok.client.n || "client"} -> ${u.host}`);
        res.writeHead(302, { location: u.toString(), "cache-control": "no-store" });
        res.end();
        return true;
      }
      json(res, 405, { error: "method not allowed" });
      return true;
    }

    if (path === "/token") {
      if (req.method !== "POST") return json(res, 405, { error: "method not allowed" }), true;
      let p;
      try {
        p = Object.fromEntries(new URLSearchParams(await readBody(req)));
      } catch {
        oauthError(res, 400, "invalid_request", "Body không hợp lệ");
        return true;
      }
      if (p.grant_type === "authorization_code") {
        const c = s.verify(p.code, "code");
        if (!c || c.c !== p.client_id || c.r !== p.redirect_uri) {
          oauthError(res, 400, "invalid_grant", "Mã không hợp lệ hoặc hết hạn");
          return true;
        }
        const challenge = b64(sha256(String(p.code_verifier ?? "")));
        if (!p.code_verifier || challenge !== c.ch) {
          oauthError(res, 400, "invalid_grant", "PKCE không khớp");
          return true;
        }
        sweep();
        if (usedCodes.has(c.j)) {
          oauthError(res, 400, "invalid_grant", "Mã đã được dùng");
          return true;
        }
        usedCodes.set(c.j, c.exp);
        json(res, 200, issueTokens(c.c));
        return true;
      }
      if (p.grant_type === "refresh_token") {
        const r = s.verify(p.refresh_token, "refresh");
        if (!r || (p.client_id && p.client_id !== r.c)) {
          oauthError(res, 400, "invalid_grant", "Refresh token không hợp lệ hoặc hết hạn");
          return true;
        }
        json(res, 200, issueTokens(r.c));
        return true;
      }
      oauthError(res, 400, "unsupported_grant_type", "Chỉ hỗ trợ authorization_code, refresh_token");
      return true;
    }
    return false;
  }

  return {
    handle,
    /** Access token OAuth còn hạn? */
    accessOk: (token) => !!s.verify(token, "access"),
    resourceMetadataUrl: (base) => `${base}/.well-known/oauth-protected-resource`,
  };
}
