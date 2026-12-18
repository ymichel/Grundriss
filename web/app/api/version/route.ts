import { NextResponse } from "next/server";
import { versionInfo } from "@/lib/version";

export const dynamic = "force-dynamic";

// Installierte und neueste veröffentlichte Version, für den Update-Hinweis in der Oberfläche
export async function GET() {
  return NextResponse.json(await versionInfo());
}
