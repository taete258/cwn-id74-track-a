import { randomUUID } from "node:crypto";
import { mkdir, unlink, writeFile } from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";
import { requireApiAuth } from "@/lib/auth";
import { migrate, tx } from "@/lib/db";
import { getUploadRoot } from "@/lib/queries";
import { admission, validateBatch, validateImage } from "@/lib/rules";

class AdmissionError extends Error {
  readonly retryAfter: number;

  constructor(retryAfter: number) {
    super("Queue capacity exceeded");
    this.name = "AdmissionError";
    this.retryAfter = retryAfter;
  }
}

function parseUrgentFlag(value: FormDataEntryValue | null): boolean {
  if (typeof value !== "string") return false;
  return ["true", "1", "on", "yes"].includes(value.trim().toLowerCase());
}

function safeExtension(filename: string): ".png" | ".jpg" {
  return filename.trim().toLowerCase().endsWith(".png") ? ".png" : ".jpg";
}

export async function POST(request: Request): Promise<NextResponse> {
  const auth = await requireApiAuth("/submit", "staff");
  if ("response" in auth) return auth.response;
  const { user } = auth;
  if (!user.unit_code) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  let formData: FormData;
  try {
    formData = await request.formData();
  } catch {
    return NextResponse.json({ error: "Expected multipart/form-data" }, { status: 400 });
  }

  const rawEntries = [...formData.getAll("files[]"), ...formData.getAll("files")];
  const files = rawEntries.filter((entry): entry is File => entry instanceof File);
  const urgent = parseUrgentFlag(formData.get("urgent"));

  if (!validateBatch(files.length, urgent)) {
    return NextResponse.json(
      { error: urgent ? "Urgent batch must contain 1 to 5 images" : "Batch must contain 1 to 30 images" },
      { status: 400 },
    );
  }

  for (const file of files) {
    if (!validateImage({ name: file.name, mime: file.type, size: file.size })) {
      return NextResponse.json(
        { error: `Invalid image '${file.name}': only JPG or PNG up to 5 MB is allowed` },
        { status: 400 },
      );
    }
  }

  await migrate();
  const uploadRoot = getUploadRoot();
  await mkdir(uploadRoot, { recursive: true });

  const writtenPaths: string[] = [];
  try {
    const prepared: Array<{ itemNo: number; filename: string; storagePath: string }> = [];
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      const storagePath = path.join(uploadRoot, `${randomUUID()}${safeExtension(file.name)}`);
      const bytes = Buffer.from(await file.arrayBuffer());
      await writeFile(storagePath, bytes);
      writtenPaths.push(storagePath);
      prepared.push({
        itemNo: index + 1,
        filename: path.basename(file.name),
        storagePath,
      });
    }

    const created = await tx(async (client) => {
      await client.query("SELECT pg_advisory_xact_lock(74)");
      const pendingRes = await client.query<{ count: string }>(
        "SELECT count(*)::text AS count FROM items WHERE NOT urgent AND status IN ('QUEUED', 'PROCESSING')",
      );
      const pending = Number(pendingRes.rows[0]?.count ?? 0);
      const retryAfter = admission(pending, prepared.length, urgent);
      if (retryAfter !== null) {
        throw new AdmissionError(retryAfter);
      }

      const batchRes = await client.query<{ id: string }>(
        "INSERT INTO batches (unit_code, user_id, urgent) VALUES ($1, $2, $3) RETURNING id::text AS id",
        [user.unit_code, user.id, urgent],
      );
      const batchId = batchRes.rows[0].id;
      const itemIds: string[] = [];
      for (const item of prepared) {
        const itemRes = await client.query<{ id: string }>(
          `INSERT INTO items (batch_id, item_no, filename, storage_path, urgent, status)
           VALUES ($1, $2, $3, $4, $5, 'QUEUED')
           RETURNING id::text AS id`,
          [batchId, item.itemNo, item.filename, item.storagePath, urgent],
        );
        itemIds.push(itemRes.rows[0].id);
      }
      return { batchId, itemIds };
    });

    return NextResponse.json(
      {
        batch_id: created.batchId,
        count: created.itemIds.length,
        urgent,
        item_ids: created.itemIds,
      },
      { status: 201 },
    );
  } catch (error) {
    await Promise.allSettled(writtenPaths.map((filePath) => unlink(filePath)));
    if (error instanceof AdmissionError) {
      return NextResponse.json(
        { error: "Queue capacity exceeded", retry_after: error.retryAfter },
        { status: 429, headers: { "Retry-After": String(error.retryAfter) } },
      );
    }
    return NextResponse.json({ error: "Failed to submit batch" }, { status: 500 });
  }
}
