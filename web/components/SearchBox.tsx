"use client";

// Search for a stock or a forecaster, with suggestions as you type.
// Without JavaScript it is a plain form that opens /search?q=..., so it always works.
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { WORDS } from "@/lib/words";

type Suggestion =
  | { kind: "stock"; ticker: string; name: string }
  | { kind: "expert"; id: number; name: string; platform: string | null };

export function SearchBox({
  placeholder = "NVDA or a name",
  button = "Check the record",
  autoFocus = false,
  defaultValue = "",
}: {
  placeholder?: string;
  button?: string;
  autoFocus?: boolean;
  defaultValue?: string;
}) {
  const router = useRouter();
  const id = useId();
  const [q, setQ] = useState(defaultValue);
  const [items, setItems] = useState<Suggestion[]>([]);
  const [active, setActive] = useState(-1);
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const query = q.trim();
    // The search page fills the box with the query it already shows: don't cover the results with a list.
    if (query && q === defaultValue) return;
    if (!query) {
      setItems([]);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      fetch(`/search/suggest?q=${encodeURIComponent(query)}`, { signal: ctrl.signal })
        .then((r) => r.json())
        .then((d: { stocks: { ticker: string; name: string }[]; experts: { id: number; name: string; platform: string | null }[] }) => {
          setItems([
            ...d.stocks.slice(0, 5).map((s) => ({ kind: "stock" as const, ...s })),
            ...d.experts.slice(0, 5).map((e) => ({ kind: "expert" as const, ...e })),
          ]);
          setActive(-1);
          setOpen(true);
        })
        .catch(() => {});
    }, 150);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [q, defaultValue]);

  useEffect(() => {
    const close = (ev: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(ev.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const href = (s: Suggestion) => (s.kind === "stock" ? `/asset/${encodeURIComponent(s.ticker)}` : `/forecaster/${s.id}`);
  const listId = `${id}-list`;
  const showList = open && items.length > 0;

  return (
    <div ref={boxRef} className="relative">
      <form
        action="/search"
        role="search"
        className="flex gap-2"
        onSubmit={(ev) => {
          if (active >= 0 && items[active]) {
            ev.preventDefault();
            router.push(href(items[active]));
          }
        }}
      >
        <label htmlFor={id} className="sr-only">
          Search for a stock or a forecaster
        </label>
        <input
          id={id}
          name="q"
          value={q}
          onChange={(ev) => setQ(ev.target.value)}
          onFocus={() => items.length && setOpen(true)}
          onKeyDown={(ev) => {
            if (!showList) return;
            if (ev.key === "ArrowDown") {
              ev.preventDefault();
              setActive((a) => Math.min(items.length - 1, a + 1));
            } else if (ev.key === "ArrowUp") {
              ev.preventDefault();
              setActive((a) => Math.max(-1, a - 1));
            } else if (ev.key === "Escape") {
              setOpen(false);
            }
          }}
          required
          autoFocus={autoFocus}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          placeholder={placeholder}
          role="combobox"
          aria-expanded={showList}
          aria-controls={showList ? listId : undefined}
          aria-autocomplete="list"
          aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
          className="h-tap min-w-0 flex-1 rounded-control border-2 border-ink bg-page px-3 text-body text-ink placeholder:text-muted"
        />
        <button type="submit" className="h-tap shrink-0 rounded-control bg-ink px-4 text-body font-semibold text-page hover:opacity-90">
          {button}
        </button>
      </form>
      {showList && (
        <ul
          id={listId}
          role="listbox"
          className="absolute inset-x-0 top-full z-20 mt-1 overflow-hidden rounded-control border-2 border-ink bg-page shadow-lg"
        >
          {items.map((s, i) => (
            <li key={s.kind === "stock" ? `s-${s.ticker}` : `e-${s.id}`} id={`${listId}-${i}`} role="option" aria-selected={i === active}>
              <a
                href={href(s)}
                className={`flex min-h-tap items-center justify-between gap-3 px-4 py-2 ${i === active ? "bg-wash" : "hover:bg-wash"}`}
              >
                <span className="min-w-0 truncate text-body text-ink">
                  {s.kind === "stock" ? (
                    <>
                      <span translate="no" className="font-extrabold">{s.ticker}</span> <span className="text-muted">{s.name}</span>
                    </>
                  ) : (
                    <span className="font-extrabold">{s.name}</span>
                  )}
                </span>
                <span className="shrink-0 text-small text-muted">
                  {s.kind === "stock" ? "Stock" : ((WORDS.source as Record<string, string>)[s.platform ?? ""] ?? "Forecaster")}
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
