import { readFile } from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";
import { requireApiAuth } from "@/lib/auth";
import { getItemImageRecord } from "@/lib/queries";

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<NextResponse> {
  const auth = await requireApiAuth("/results");
  if ("response" in auth) return auth.response;

  const { id } = await context.params;
  if (!/^\d+$/.test(id)) {
    return NextResponse.json({ error: "Invalid item id" }, { status: 400 });
  }

  const item = await getItemImageRecord(id);
  if (!item) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }
  if (auth.user.role === "staff" && item.unit_code !== auth.user.unit_code) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  let bytes: Buffer;
  try {
    bytes = await readFile(path.resolve(item.storage_path));
  } catch {
    return NextResponse.json({ error: "Image file not found" }, { status: 404 });
  }

  const isPng = item.filename.trim().toLowerCase().endsWith(".png");
  return new NextResponse(new Uint8Array(bytes), {
    status: 200,
    headers: {
      "Content-Type": isPng ? "image/png" : "image/jpeg",
      "X-Content-Type-Options": "nosniff",
      "Cache-Control": "private, max-age=60",
    },
  });
}
