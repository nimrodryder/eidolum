import { NextResponse } from "next/server";
import { cleanTicker } from "@/lib/api";
import { isOn } from "@/lib/switches";

// The "Their calls on one stock" form sends ?t=MU here; go on to the stock's own address.
export async function GET(req: Request, { params }: RouteContext<"/forecaster/[id]/stock">) {
  const { id } = await params;
  if (!isOn("stockCalls") || !/^\d{1,9}$/.test(id)) return new NextResponse("Not found", { status: 404 });
  const url = new URL(req.url);
  const t = cleanTicker(url.searchParams.get("t") ?? "");
  const to = t ? `/forecaster/${id}/stock/${encodeURIComponent(t)}` : `/forecaster/${id}#by-stock`;
  return NextResponse.redirect(new URL(to, url), 303);
}
