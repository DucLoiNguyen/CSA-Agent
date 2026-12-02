// Ghi tin vào SQLite (bản gốc, đồng bộ, chạy offline). Bản Ubuntu không dùng MongoDB Atlas.
import { openDb } from "./db.js";

export async function openStore(log = console.log) {
  const sqlite = openDb();
  log("Ghi tin vào SQLite.");
  return {
    sqlite,
    hasMongo: false,
    upsertGroup: (id, name) => sqlite.upsertGroup(id, name),
    insertMessage: (m) => sqlite.insertMessage(m),
    markRecalled: (groupId, msgId) => sqlite.markRecalled(groupId, msgId),
    async close() {
      sqlite.close();
    },
  };
}
