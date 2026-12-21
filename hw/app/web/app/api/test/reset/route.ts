import { readdir, unlink } from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";
import { isTestApiAuthorized } from "@/lib/auth";
import { migrate } from "@/lib/db";
import { resetAll } from "@/lib/dispatcher";
import { getUploadRoot } from "@/lib/queries";

export async function POST(request: Request): Promise<NextResponse> {
  if (!isTestApiAuthorized(request)) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  await migrate();
  await resetAll();

  const uploadRoot = getUploadRoot();
  try {
    const entries = await readdir(uploadRoot);
    await Promise.allSettled(entries.map((entry) => unlink(path.join(uploadRoot, entry))));
  } catch {
    // Upload directory may not exist yet before the first submission.
  }

  return NextResponse.json({ ok: true }, { status: 200 });
}
