import { NextResponse } from "next/server";
import { requireApiAuth } from "@/lib/auth";
import { migrate, tx } from "@/lib/db";
import { validateReason, type Status } from "@/lib/rules";

const ALLOWED_STATUSES: ReadonlySet<Status> = new Set(["OK", "WARN", "ALERT", "INVALID"]);

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<NextResponse> {
  const auth = await requireApiAuth("/results", "reviewer");
  if ("response" in auth) return auth.response;

  const { id } = await context.params;
  if (!/^\d+$/.test(id)) {
    return NextResponse.json({ error: "Invalid item id" }, { status: 400 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }
  if (typeof body !== "object" || body === null) {
    return NextResponse.json({ error: "Invalid request body" }, { status: 400 });
  }

  const { status, reason } = body as Record<string, unknown>;
  if (typeof status !== "string" || !ALLOWED_STATUSES.has(status as Status)) {
    return NextResponse.json({ error: "Invalid target status" }, { status: 400 });
  }
  if (typeof reason !== "string" || !validateReason(reason)) {
    return NextResponse.json({ error: "Reason must be at least 10 characters" }, { status: 400 });
  }

  await migrate();
  const trimmedReason = reason.trim();
  const outcome = await tx(async (client) => {
    const itemRes = await client.query<{
      id: string;
      status: string;
      original_status: string | null;
    }>(
      "SELECT id::text AS id, status, original_status FROM items WHERE id = $1 FOR UPDATE",
      [id],
    );
    const item = itemRes.rows[0];
    if (!item) return { kind: "not_found" as const };
    if (item.status === "QUEUED" || item.status === "PROCESSING" || item.status === "ERROR") {
      return { kind: "conflict" as const, status: item.status };
    }

    await client.query(
      `INSERT INTO overrides (item_id, user_id, from_status, to_status, reason)
       VALUES ($1, $2, $3, $4, $5)`,
      [item.id, auth.user.id, item.status, status, trimmedReason],
    );
    await client.query("UPDATE items SET status = $2 WHERE id = $1", [item.id, status]);
    return {
      kind: "ok" as const,
      id: item.id,
      from_status: item.status,
      to_status: status,
      original_status: item.original_status,
    };
  });

  if (outcome.kind === "not_found") {
    return NextResponse.json({ error: "Item not found" }, { status: 404 });
  }
  if (outcome.kind === "conflict") {
    return NextResponse.json(
      { error: `Cannot override item in status ${outcome.status}` },
      { status: 409 },
    );
  }

  return NextResponse.json(
    {
      ok: true,
      id: outcome.id,
      from_status: outcome.from_status,
      to_status: outcome.to_status,
      original_status: outcome.original_status,
    },
    { status: 200 },
  );
}
