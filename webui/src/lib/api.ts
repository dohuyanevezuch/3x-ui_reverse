import { apiBase } from "./dialog";
let csrf = "";
const base = apiBase(window.location.pathname);
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}
export const setCsrf = (value: string) => {
  csrf = value;
};
export async function downloadPdf(): Promise<void> {
  const response = await fetch(`${base}downloads/panel.pdf`, {
    credentials: "same-origin",
  });
  if (!response.ok) {
    if (response.status === 401)
      window.dispatchEvent(new Event("xr-unauthorized"));
    throw new Error(
      response.status === 404
        ? "PDF ещё не создан. Сначала откройте создание параметров подключения."
        : `Не удалось скачать PDF (${response.status}).`,
    );
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = "3x-ui-parameters.pdf";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      method,
      credentials: "same-origin",
      headers: {
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(method !== "GET" && csrf ? { "X-CSRF-Token": csrf } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new Error(
      "Нет соединения с сервером. Проверьте сеть и повторите попытку.",
    );
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401)
      window.dispatchEvent(new Event("xr-unauthorized"));
    throw new ApiError(
      typeof data?.detail === "string"
        ? data.detail
        : `Ошибка сервера (${response.status}).`,
      response.status,
    );
  }
  return data as T;
}
