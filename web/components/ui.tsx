import Link from "next/link";
import type { Direction, Expert, Result } from "@/lib/data";
import { old, pct } from "@/lib/site";

const sourceLabel: Record<string, string> = { "Wall St": "Wall St analyst", YouTube: "YouTube", X: "X account" };

export function SourceLabel({ source }: { source: string }) {
  return <span>{sourceLabel[source] ?? source}</span>;
}

export function ExpertLink({ id, name, className = "" }: { id: number; name: string; className?: string }) {
  // Experts without a rebuilt page yet open on the old site.
  return (
    <Link href={`/forecaster/${id}`} className={`text-link underline-offset-2 hover:underline ${className}`}>
      {name}
    </Link>
  );
}

export function Said({ direction }: { direction: Direction }) {
  if (direction === "up") return <span className="font-medium text-up">▲ Up</span>;
  if (direction === "down") return <span className="font-medium text-down">▼ Down</span>;
  return <span className="font-medium text-muted">Hold</span>;
}

export function Outcome({ result }: { result: Result }) {
  const map: Record<Result, [string, string]> = {
    right: ["Right", "bg-up/10 text-up"],
    wrong: ["Wrong", "bg-down/10 text-down"],
    close: ["Close", "bg-wash text-muted"],
    open: ["Waiting", "bg-wash text-muted"],
  };
  const [label, cls] = map[result];
  return <span className={`inline-block rounded-full px-2.5 py-0.5 text-sm font-medium ${cls}`}>{label}</span>;
}

export function ExpertRow({ e, showRank = true }: { e: Expert; showRank?: boolean }) {
  return (
    <li className="flex items-center gap-3 py-3.5">
      {showRank && <span className="num w-6 shrink-0 text-right text-muted">{e.rank}</span>}
      <div className="min-w-0 flex-1">
        <ExpertLink id={e.id} name={e.name} className="block truncate text-[17px] font-semibold" />
        <p className="mt-0.5 text-sm text-muted">
          <SourceLabel source={e.source} /> · Right on <span className="num">{e.right}</span> of{" "}
          <span className="num">{e.checked}</span> calls
          {e.fewCalls && <span> · few calls so far</span>}
        </p>
      </div>
      <div className="shrink-0 text-right">
        <p className={`num text-xl font-semibold ${e.beatSp >= 0 ? "text-up" : "text-down"}`}>{pct(e.beatSp, true)}</p>
        <p className="text-xs text-muted">vs S&amp;P 500</p>
      </div>
    </li>
  );
}

export function SectionTitle({ children, sub }: { children: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="mt-10">
      <h2 className="text-xl font-semibold tracking-tight">{children}</h2>
      {sub && <p className="mt-1 text-[15px] leading-6 text-muted">{sub}</p>}
    </div>
  );
}

export function OldSiteLink({ path, children }: { path: string; children: React.ReactNode }) {
  return (
    <a href={old(path)} className="text-link underline-offset-2 hover:underline">
      {children}
    </a>
  );
}
