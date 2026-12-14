// Link tải tệp có hạn: /files/<group_id>/<msg_id>?exp=<giây unix>&sig=<HMAC-SHA256>.
// Khoá ký suy ra từ MCP_TOKEN, nên đổi token thì mọi link cũ hết hiệu lực. Link không cần header Authorization
// (để agent/người tải bằng trình duyệt hay curl), nhưng chỉ dùng được trong thời hạn.
import crypto from "node:crypto";
import fs from "node:fs";

export const LINK_TTL_SEC = 3600;

const keyOf = (token) => crypto.createHash("sha256").update(`zalo-mcp/files:${token}`).digest();
const mac = (key, groupId, msgId, exp) =>
  crypto.createHmac("sha256", key).update(`${groupId}\n${msgId}\n${exp}`).digest("base64url");

/** Trả hàm (groupId, msgId) -> { url, expires_at } hoặc null nếu không biết địa chỉ công khai. */
export function makeLinker({ token, baseUrl, ttlSec = LINK_TTL_SEC, now = () => Date.now() }) {
  if (!baseUrl || !token) return () => null;
  const key = keyOf(token);
  const base = baseUrl.replace(/\/+$/, "");
  return (groupId, msgId) => {
    const exp = Math.floor(now() / 1000) + ttlSec;
    const sig = mac(key, groupId, msgId, exp);
    return {
      url: `${base}/files/${encodeURIComponent(groupId)}/${encodeURIComponent(msgId)}?exp=${exp}&sig=${sig}`,
      expires_at: new Date(exp * 1000).toISOString(),
    };
  };
}

/** Kiểm tra chữ ký + hạn. Trả { groupId, msgId } hoặc null. */
export function verifyLink(url, token, now = Date.now()) {
  const m = /^\/files\/([^/]+)\/([^/]+)$/.exec(url.pathname);
  if (!m || !token) return null;
  const groupId = decodeURIComponent(m[1]);
  const msgId = decodeURIComponent(m[2]);
  const exp = Number(url.searchParams.get("exp"));
  const sig = url.searchParams.get("sig") || "";
  if (!Number.isInteger(exp) || exp * 1000 < now) return null;
  const want = Buffer.from(mac(keyOf(token), groupId, msgId, exp));
  const got = Buffer.from(sig);
  if (got.length !== want.length || !crypto.timingSafeEqual(got, want)) return null;
  return { groupId, msgId };
}

/** Gửi tệp về client (luôn tải xuống, không hiển thị trong trình duyệt). */
export function sendFile(res, att) {
  const ascii = att.name.replace(/[^\x20-\x7e]/g, "_").replace(/["\\]/g, "_");
  res.writeHead(200, {
    "content-type": att.mime,
    "content-length": att.size,
    "content-disposition": `attachment; filename="${ascii}"; filename*=UTF-8''${encodeURIComponent(att.name)}`,
    "x-content-type-options": "nosniff",
    "cache-control": "private, no-store",
  });
  fs.createReadStream(att.file).pipe(res);
}
