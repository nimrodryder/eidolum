// "Your list": people a reader saved on this device. No account, nothing
// leaves the browser. Kept small and plain so it can move to accounts later.

/** record: their tally when saved ("50 right, 9 close, 21 wrong of 80 checked"); at: that day (YYYY-MM-DD). */
export type Saved = { id: number; name: string; record?: string; at?: string };

export const SAVED_KEY = "eidolum_saved_forecasters";
export const SAVED_MAX = 20;

export function readSaved(): Saved[] {
  try {
    const raw = JSON.parse(localStorage.getItem(SAVED_KEY) ?? "[]");
    return Array.isArray(raw)
      ? raw.filter((s) => Number.isInteger(s?.id) && typeof s?.name === "string").slice(0, SAVED_MAX)
      : [];
  } catch {
    return [];
  }
}

export function writeSaved(list: Saved[]) {
  try {
    localStorage.setItem(SAVED_KEY, JSON.stringify(list.slice(0, SAVED_MAX)));
    window.dispatchEvent(new Event("eidolum-saved"));
  } catch {
    // Private mode or storage off: the button says it could not save.
  }
}
