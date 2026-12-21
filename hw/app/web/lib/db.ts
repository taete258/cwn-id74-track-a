import { Pool, type PoolClient, type QueryResult, type QueryResultRow } from "pg";
import { hashPassword } from "./password";
import { SCHEMA_SQL } from "./schema";

const aiMode = process.env.AI_MODE ?? "mock";
if (aiMode !== "mock" && aiMode !== "gpu") {
  throw new Error(`Invalid AI_MODE '${aiMode}'; expected 'mock' or 'gpu'.`);
}
if (aiMode === "gpu" && !process.env.APP_PASSWORD?.trim()) {
  throw new Error("APP_PASSWORD must be set when AI_MODE=gpu; refusing to seed test passwords.");
}

const globalForDb = globalThis as typeof globalThis & { sitegatePool?: Pool };
export const pool = globalForDb.sitegatePool ?? new Pool({
  connectionString: process.env.DATABASE_URL,
  max: Number(process.env.DB_POOL_SIZE ?? 12),
  idleTimeoutMillis: 30_000,
  connectionTimeoutMillis: 5_000,
});
if (process.env.NODE_ENV !== "production") globalForDb.sitegatePool = pool;

export async function tx<T>(fn: (client: PoolClient) => Promise<T>): Promise<T> {
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    const result = await fn(client);
    await client.query("COMMIT");
    return result;
  } catch (error) {
    await client.query("ROLLBACK");
    throw error;
  } finally {
    client.release();
  }
}

export async function query<T extends QueryResultRow = QueryResultRow>(
  text: string,
  values?: readonly unknown[],
): Promise<QueryResult<T>> {
  return pool.query<T>(text, values as unknown[] | undefined);
}

let migrationPromise: Promise<void> | undefined;

async function runMigrations(): Promise<void> {
  await tx(async (client) => {
    // Session advisory lock is released in finally, including on migration failure.
    await client.query("SELECT pg_advisory_lock(740006)");
    try {
      await client.query(SCHEMA_SQL);
      await client.query("INSERT INTO units (code, name) VALUES ($1, $2), ($3, $4) ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name", ["U1", "ไซต์ 1", "U2", "ไซต์ 2"]);

      const password = aiMode === "mock" ? "Hw-test-pass" : process.env.APP_PASSWORD!;
      const passwordHash = await hashPassword(password);
      await client.query(
        `INSERT INTO users (username, password_hash, role, unit_code) VALUES
         ('staff1', $1, 'staff', 'U1'), ('staff2', $1, 'staff', 'U2'),
         ('reviewer1', $1, 'reviewer', NULL), ('admin1', $1, 'admin', NULL)
         ON CONFLICT (username) DO UPDATE SET
           password_hash = EXCLUDED.password_hash, role = EXCLUDED.role, unit_code = EXCLUDED.unit_code`,
        [passwordHash],
      );
    } finally {
      await client.query("SELECT pg_advisory_unlock(740006)");
    }
  });
}

/** Idempotently create/upgrade the schema and seed the two units and four accounts. */
export async function migrate(): Promise<void> {
  if (!migrationPromise) {
    migrationPromise = runMigrations().catch((error: unknown) => {
      migrationPromise = undefined;
      throw error;
    });
  }
  return migrationPromise;
}
