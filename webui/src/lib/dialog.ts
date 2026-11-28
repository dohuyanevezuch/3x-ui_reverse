import type { NativeDialog } from "./types";
type ItemDialog = Pick<NativeDialog, "cmd" | "items" | "default">;
export function dialogItems(dialog: ItemDialog) {
  const items = dialog.items || [],
    step = ["check", "radio"].includes(dialog.cmd) ? 3 : 2;
  return Array.from({ length: Math.floor(items.length / step) }, (_, i) => ({
    id: items[i * step],
    label: items[i * step + 1],
    on: items[i * step + 2] === "ON",
  }));
}
export function initialSelection(dialog: ItemDialog) {
  return dialogItems(dialog)
    .filter((i) => i.on || i.id === dialog.default)
    .map((i) => i.id);
}
export function plainText(value?: string) {
  return (value || "").replace(/\{(?:\/|[a-z]+)\}/g, "");
}
export function apiBase(path: string) {
  return `${path.replace(/\/+$/, "")}/api/`;
}
