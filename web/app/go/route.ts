import { redirect } from "next/navigation";
import type { NextRequest } from "next/server";

// Plain form lookup that works without JavaScript: /go?q=mu -> /asset/MU
export async function GET(request: NextRequest) {
  const q = (request.nextUrl.searchParams.get("q") ?? "").trim().toUpperCase().replace(/[^A-Z0-9.^-]/g, "").slice(0, 12);
  redirect(q ? `/asset/${q}` : "/");
}
