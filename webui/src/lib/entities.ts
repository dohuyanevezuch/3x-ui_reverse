import type { Entity } from "./types";

function formatBytes(value: number): string {
  if (!value) return "0 Б";
  if (value >= 1073741824) return `${(value / 1073741824).toFixed(1)} ГБ`;
  return `${(value / 1048576).toFixed(1)} МБ`;
}

export function userTraffic(user: Entity): string {
  const used =
    Number(user.traffic?.up ?? user.up ?? 0) +
    Number(user.traffic?.down ?? user.down ?? 0);
  const total = Number(user.totalGB ?? 0);
  return formatBytes(used) + (total ? ` / ${formatBytes(total)}` : "");
}

export function userStatus(user: Entity): {
  label: string;
  tone: "active" | "muted" | "danger";
} {
  if (user.state === "expired") return { label: "Срок истёк", tone: "danger" };
  if (user.state === "depleted")
    return { label: "Лимит исчерпан", tone: "danger" };
  if (user.state === "disabled" || user.enable === false)
    return { label: "Отключён", tone: "muted" };
  if (user.state === "online" || user.online === true)
    return { label: "В сети", tone: "active" };
  if (user.state === "idle") return { label: "Не в сети", tone: "muted" };
  return { label: "Включён", tone: "active" };
}
