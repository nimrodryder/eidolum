"use client";

// Search for a stock or a forecaster, with suggestions as you type.
// Without JavaScript it is a plain form that opens /search?q=..., so it always works.
// Extras for people who come back: the last 5 places opened from search show up
// when the box is empty ("Recent"), and "/" jumps to the box from anywhere on the page.
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { WORDS } from "@/lib/words";

type Suggestion =
  | { kind: "stock"; ticker: string; name: string }
  | { kind: "expert"; id: number; name: string; platform: string | null; checked?: number | null; accuracy?: number | null };

const RECENT_KEY = "eidolum_recent_search";
const RECENT_MAX = 5;

function readRecent(): Suggestion[] {
  try {
    const v = JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(v) ? (v as Suggestion[]).slice(0, RECENT_MAX) : [];
  } catch {
    return [];
  }
}

const keyOf = (s: Suggestion) => (s.kind === "stock" ? `s-${s.ticker}` : `e-${s.id}`);

function remember(s: Suggestion) {
  try {
    const next = [s, ...readRecent().filter((r) => keyOf(r) !== keyOf(s))].slice(0, RECENT_MAX);
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch {
    // Private mode or storage off: search still works, there is just no "Recent".
  }
}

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
  const inputRef = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState(defaultValue);
  const [emptyHint, setEmptyHint] = useState(false);
  const [items, setItems] = useState<Suggestion[]>([]);
  const [recent, setRecent] = useState<Suggestion[]>([]);
  const [active, setActive] = useState(-1);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  // The query the shown suggestions belong to, so "nothing matches" only shows for a finished search.
  const [doneFor, setDoneFor] = useState("");
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const query = q.trim();
    // The search page fills the box with the query it already shows: don't cover the results with a list.
    if (query && q === defaultValue) return;
    if (!query) {
      setItems([]);
      setLoading(false);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      setLoading(true);
      fetch(`/search/suggest?q=${encodeURIComponent(query)}`, { signal: ctrl.signal })
        .then((r) => r.json())
        .then((d: { stocks: { ticker: string; name: string }[]; experts: { id: number; name: string; platform: string | null; checked?: number | null; accuracy?: number | null }[] }) => {
          setItems([
            ...d.stocks.slice(0, 5).map((s) => ({ kind: "stock" as const, ...s })),
            ...d.experts.slice(0, 5).map((e) => ({ kind: "expert" as const, ...e })),
          ]);
          setActive(-1);
          setOpen(true);
          setDoneFor(query);
        })
        .catch(() => {})
        .finally(() => {
          if (!ctrl.signal.aborted) setLoading(false);
        });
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
    // "/" jumps to the search box, unless you are already typing somewhere.
    const slash = (ev: KeyboardEvent) => {
      if (ev.key !== "/" || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      const el = ev.target as HTMLElement | null;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      // A box hidden at this width (display: none) leaves the key to the site-wide handler.
      if (!inputRef.current || inputRef.current.offsetParent === null) return;
      ev.preventDefault();
      inputRef.current.focus();
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", slash);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", slash);
    };
  }, []);

  const href = (s: Suggestion) => (s.kind === "stock" ? `/asset/${encodeURIComponent(s.ticker)}` : `/forecaster/${s.id}`);
  const listId = `${id}-list`;
  const showingRecent = q.trim() === "" && recent.length > 0;
  const shown = showingRecent ? recent : items;
  const showList = open && shown.length > 0;
  const noMatch = open && !loading && !showingRecent && items.length === 0 && q.trim() !== "" && doneFor === q.trim();
  const status = emptyHint ? "Type a stock symbol like NVDA, or part of a name, then press the button." : noMatch ? `Nothing matches ${q.trim()}.` : loading ? "Searching…" : showList ? `${shown.length} ${showingRecent ? "recent" : "suggestions"}, use the arrow keys to pick one.` : "";

  return (
    <div ref={boxRef} className="relative">
      <form
        action="/search"
        role="search"
        className="flex flex-wrap gap-2"
        noValidate
        onSubmit={(ev) => {
          if (q.trim() === "") {
            ev.preventDefault();
            setEmptyHint(true);
            inputRef.current?.focus();
            return;
          }
          if (showList && active >= 0 && shown[active]) {
            ev.preventDefault();
            remember(shown[active]);
            router.push(href(shown[active]));
          }
        }}
      >
        <label htmlFor={id} className="sr-only">
          Search for a stock or a forecaster
        </label>
        <div className="relative min-w-40 flex-1">
          <input
            ref={inputRef}
            id={id}
            name="q"
            value={q}
            onChange={(ev) => {
              setQ(ev.target.value);
              setEmptyHint(false);
              setOpen(true);
            }}
            onFocus={() => {
              setRecent(readRecent());
              setOpen(true);
            }}
            onKeyDown={(ev) => {
              if (ev.key === "Escape") {
                setOpen(false);
                return;
              }
              if (!showList) {
                if (ev.key === "ArrowDown" && shown.length > 0) {
                  ev.preventDefault();
                  setOpen(true);
                }
                return;
              }
              if (ev.key === "ArrowDown") {
                ev.preventDefault();
                setActive((a) => Math.min(shown.length - 1, a + 1));
              } else if (ev.key === "ArrowUp") {
                ev.preventDefault();
                setActive((a) => Math.max(-1, a - 1));
              }
            }}
            autoFocus={autoFocus}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder={placeholder}
            role="combobox"
            aria-expanded={showList}
            aria-controls={showList ? listId : undefined}
            aria-autocomplete="list"
            aria-keyshortcuts="/"
            data-slash-target=""
            aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
            className="h-tap w-full rounded-control border-2 border-ink bg-page pl-3 pr-tap text-body text-ink placeholder:text-muted max-sm:placeholder:text-small"
          />
          {q && (
            <button
              type="button"
              aria-label="Clear the search"
              onClick={() => {
                setQ("");
                setItems([]);
                setActive(-1);
                inputRef.current?.focus();
              }}
              className="absolute inset-y-0 right-0 flex w-tap items-center justify-center text-lead text-muted hover:text-ink"
            >
              <span aria-hidden="true">×</span>
            </button>
          )}
          {!q && (
            <kbd aria-hidden="true" title="Press / to search from any page" className="pointer-events-none absolute inset-y-0 right-3 my-auto hidden h-6 items-center rounded-control border border-line px-1.5 text-small text-muted sm:flex">
              /
            </kbd>
          )}
        </div>
        <button type="submit" className="h-tap shrink-0 rounded-control bg-ink px-4 text-body font-semibold text-page hover:opacity-90">
          {button}
        </button>
      </form>
      <p role="status" className="sr-only">
        {status}
      </p>
      {emptyHint && !showList && (
        <p aria-hidden="true" className="mt-2 text-small font-semibold text-ink">Type a stock symbol like NVDA, or part of a name, then press the button.</p>
      )}
      {loading && !showList && (
        <p aria-hidden="true" className="absolute inset-x-0 top-full z-20 mt-1 rounded-control border-2 border-ink bg-page px-4 py-2.5 text-small text-muted">
          Searching…
        </p>
      )}
      {noMatch && (
        <p aria-hidden="true" className="absolute inset-x-0 top-full z-20 mt-1 rounded-control border-2 border-ink bg-page px-4 py-2.5 text-small text-ink">
          Nothing on the record matches &ldquo;{q.trim()}&rdquo;. Try a stock symbol like NVDA, or part of a name.
        </p>
      )}
      {showList && (
        <div className="absolute inset-x-0 top-full z-20 mt-1 overflow-hidden rounded-control border-2 border-ink bg-page shadow-lg">
          {showingRecent && (
            <p className="flex items-center justify-between gap-3 pl-4 text-small font-semibold text-muted">
              Recent
              <button
                type="button"
                onMouseDown={(ev) => ev.preventDefault()}
                onClick={() => {
                  try {
                    localStorage.removeItem(RECENT_KEY);
                  } catch {}
                  setRecent([]);
                  inputRef.current?.focus();
                }}
                className="min-h-tap px-4 font-semibold text-ink underline underline-offset-4 hover:decoration-2"
              >
                Clear recent
              </button>
            </p>
          )}
          <ul id={listId} role="listbox" aria-label={showingRecent ? "Recent" : "Suggestions"}>
            {shown.map((s, i) => (
              <li key={keyOf(s)} id={`${listId}-${i}`} role="option" aria-selected={i === active}>
                <a
                  href={href(s)}
                  onClick={() => remember(s)}
                  className={`flex min-h-tap items-center justify-between gap-3 border-l-4 px-4 py-2 ${i === active ? "border-ink bg-wash" : "border-transparent hover:bg-wash"}`}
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
                  <span className="shrink-0 text-right text-small text-muted">
                    {s.kind === "stock" ? "Stock" : ((WORDS.source as Record<string, string>)[s.platform ?? ""] ?? "Forecaster")}
                    {s.kind === "expert" && s.checked ? (
                      <span className="num block">
                        {s.checked} checked calls
                      </span>
                    ) : null}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
