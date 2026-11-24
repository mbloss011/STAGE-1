export type View = "chat" | "team" | "files" | "board" | "goals" | "ideas" | "memory" | "usage" | "extensions" | "settings";
export const VIEWS: View[] = ["chat", "team", "files", "board", "goals", "ideas", "memory", "usage", "extensions", "settings"];

export function go(view: View, sub?: string | null) {
  location.hash = sub ? `/${view}/${sub}` : `/${view}`;
}
