import words from "@/design/words.json";

export const WORDS = words;
export type ResultKey = keyof typeof words.result;
export type DirectionKey = keyof typeof words.direction;

/** "bullish" / "bearish" / "neutral" from the API -> up / down / neutral. */
export function dirKey(d: string | null | undefined): DirectionKey {
  if (d === "bullish" || d === "up") return "up";
  if (d === "bearish" || d === "down") return "down";
  return "neutral";
}

/** "hit" / "near" / "miss" / "correct" / "pending" from the API -> right / close / wrong / open. */
export function resultKey(o: string | null | undefined): ResultKey {
  switch (o) {
    case "hit":
    case "correct":
      return "right";
    case "near":
      return "close";
    case "miss":
    case "incorrect":
      return "wrong";
    default:
      return "open";
  }
}

export function sourceLabel(platform: string | null | undefined): string {
  const map = words.source as Record<string, string>;
  return (platform && map[platform]) || map.institutional;
}
