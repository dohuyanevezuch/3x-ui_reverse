import { useEffect, useState } from "react";
import {
  Check,
  ChevronRight,
  Copy,
  FileText,
  LoaderCircle,
  Terminal,
  TriangleAlert,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { Progress } from "@/components/ui/progress";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { api } from "@/lib/api";
import { dialogItems, initialSelection, plainText } from "@/lib/dialog";
import type { NativeDialog, Session } from "@/lib/types";

const terminalStates = [
  "completed",
  "done",
  "failed",
  "cancelled",
  "canceled",
  "error",
  "timed_out",
];
export function Operation({
  session,
  onChange,
  onClose,
}: {
  session: Session;
  onChange: (session: Session) => void;
  onClose: () => void;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [showLog, setShowLog] = useState(false);
  const finished = terminalStates.includes(session.state);
  useEffect(() => {
    if (finished) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await api<Session>(
          `sessions/${encodeURIComponent(session.id)}`,
          "GET",
          undefined,
          controller.signal,
        );
        onChange(next);
        setError("");
      } catch (e) {
        if (!controller.signal.aborted) setError((e as Error).message);
      }
      if (!controller.signal.aborted) timer = setTimeout(poll, 800);
    };
    timer = setTimeout(poll, 500);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [session.id, finished, onChange]);
  async function answer(rc: number, value = "") {
    if (!session.dialog) return;
    setBusy(true);
    setError("");
    try {
      onChange(
        await api<Session>(
          `sessions/${encodeURIComponent(session.id)}/answer`,
          "POST",
          { dialog_id: session.dialog.id, rc, value },
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function close() {
    if (finished) {
      onClose();
      return;
    }
    setBusy(true);
    try {
      await api(`sessions/${encodeURIComponent(session.id)}`, "DELETE");
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const failed = ["failed", "error", "timed_out"].includes(session.state);
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) void close();
      }}
    >
      <DialogContent
        className="operation-dialog"
        onInteractOutside={(e) => e.preventDefault()}
      >
        <DialogHeader>
          <div className="eyebrow mb-2">
            <Terminal size={13} /> Операция на сервере
          </div>
          <DialogTitle>
            {plainText(session.dialog?.title) ||
              (finished
                ? failed
                  ? "Операция завершилась с ошибкой"
                  : "Операция завершена"
                : "Подготовка операции")}
          </DialogTitle>
          <DialogDescription>
            {finished
              ? "Результат выполнения команды"
              : "Изменения выполняются существующим менеджером сервера."}
          </DialogDescription>
        </DialogHeader>
        {error && (
          <div className="error-box" role="alert">
            <TriangleAlert size={16} />
            {error}
          </div>
        )}
        {finished ? (
          <div className="result-state">
            <span className={failed ? "result-icon failed" : "result-icon"}>
              {failed ? <TriangleAlert /> : <Check />}
            </span>
            <h3>
              {failed
                ? "Не удалось завершить операцию"
                : session.state === "cancelled"
                  ? "Операция отменена"
                  : "Готово"}
            </h3>
            {session.error && <p>{session.error}</p>}
            <Button onClick={onClose}>Закрыть</Button>
          </div>
        ) : session.dialog ? (
          <NativeForm
            key={session.dialog.id}
            dialog={session.dialog}
            busy={busy}
            answer={answer}
          />
        ) : (
          <div className="loading-line">
            <LoaderCircle className="animate-spin" size={20} /> Ожидание ответа
            сервера…
          </div>
        )}
        {session.output && (
          <div className="operation-log">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowLog(!showLog)}
            >
              <FileText /> {showLog ? "Скрыть" : "Показать"} журнал
            </Button>
            {showLog && <pre>{plainText(String(session.output))}</pre>}
          </div>
        )}
        {!finished && (
          <div className="operation-close">
            <Button
              variant="ghost"
              size="sm"
              disabled={busy}
              onClick={() => void close()}
            >
              Остановить и закрыть
            </Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function NativeForm({
  dialog: d,
  busy,
  answer,
}: {
  dialog: NativeDialog;
  busy: boolean;
  answer: (rc: number, value?: string) => Promise<void>;
}) {
  const [value, setValue] = useState(d.default ?? d.value ?? "");
  const [selected, setSelected] = useState<string[]>(initialSelection(d));
  const [copied, setCopied] = useState("");
  const items = dialogItems(d);
  const toggle = (id: string) =>
    setSelected((v) =>
      d.cmd === "radio"
        ? [id]
        : v.includes(id)
          ? v.filter((i) => i !== id)
          : [...v, id],
    );
  const cancel = (
    <Button
      type="button"
      variant="outline"
      disabled={busy}
      onClick={() => void answer(1)}
    >
      {d.cancel || d.no || "Назад"}
    </Button>
  );
  if (
    d.cmd === "gauge" ||
    d.cmd === "splash" ||
    d.cmd === "suspend" ||
    d.cmd === "resume"
  )
    return (
      <div className="progress-body" aria-live="polite">
        <div className="loading-line">
          <LoaderCircle className="animate-spin" size={20} />
          {plainText(d.status || d.text) || "Выполняется…"}
        </div>
        {d.pct !== undefined && (
          <>
            <Progress value={Math.max(0, Math.min(100, d.pct))} />
            <span className="mono text-xs">{d.pct}%</span>
          </>
        )}
        {d.phases?.map((phase, i) => (
          <div className="phase" key={i}>
            {["done", "ok"].includes(d.states?.[i] || "") ? (
              <Check size={16} />
            ) : d.states?.[i] === "error" ? (
              <TriangleAlert size={16} />
            ) : (
              <span className="phase-dot" />
            )}
            {plainText(phase)}
          </div>
        ))}
      </div>
    );
  if (d.cmd === "menu")
    return (
      <div>
        <p className="dialog-text">{plainText(d.text)}</p>
        <div className="native-menu">
          {items.map((item) =>
            item.id.startsWith("#") ? (
              <div className="menu-heading" key={item.id}>
                {plainText(item.label)}
              </div>
            ) : (
              <button
                className={`menu-option ${item.label.includes("{red}") ? "danger-option" : ""}`}
                key={item.id}
                disabled={busy}
                onClick={() => void answer(0, item.id)}
              >
                <span>
                  {plainText(item.label)
                    .split("\t")
                    .map((part, i) => (
                      <span className={i ? "menu-meta" : ""} key={i}>
                        {part}
                      </span>
                    ))}
                </span>
                <ChevronRight size={15} />
              </button>
            ),
          )}
        </div>
        <div className="dialog-actions">{cancel}</div>
      </div>
    );
  if (d.cmd === "input" || d.cmd === "edit")
    return (
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void answer(0, value);
        }}
      >
        <label className="dialog-text block" htmlFor="native-input">
          {plainText(d.text)}
        </label>
        {d.cmd === "edit" ? (
          <Textarea
            id="native-input"
            className="code-editor"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            autoFocus
            spellCheck={false}
          />
        ) : (
          <Input
            id="native-input"
            type={
              d.password || /парол[ья]|password/i.test(d.title || "")
                ? "password"
                : "text"
            }
            value={value}
            onChange={(e) => setValue(e.target.value)}
            autoFocus
            autoComplete="off"
          />
        )}
        <div className="dialog-actions">
          {cancel}
          <Button disabled={busy} type="submit">
            {busy && <LoaderCircle className="animate-spin" />}
            {d.cmd === "edit" ? "Сохранить" : "Продолжить"}
          </Button>
        </div>
      </form>
    );
  if (d.cmd === "check" || d.cmd === "radio")
    return (
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void answer(0, selected.join("\n"));
        }}
      >
        <p className="dialog-text">{plainText(d.text)}</p>
        <div className="native-checks">
          {items.map((item) =>
            item.id.startsWith("#") ? (
              <div className="menu-heading" key={item.id}>
                {plainText(item.label)}
              </div>
            ) : (
              <label className="native-check" key={item.id}>
                {d.cmd === "radio" ? (
                  <input
                    type="radio"
                    name="native-radio"
                    checked={selected.includes(item.id)}
                    onChange={() => toggle(item.id)}
                  />
                ) : (
                  <Checkbox
                    checked={selected.includes(item.id)}
                    onCheckedChange={() => toggle(item.id)}
                  />
                )}
                <span>{plainText(item.label).replace(/\t/g, " · ")}</span>
              </label>
            ),
          )}
        </div>
        <div className="dialog-actions">
          {cancel}
          <Button
            disabled={busy || (d.cmd === "radio" && !selected.length)}
            type="submit"
          >
            Продолжить
          </Button>
        </div>
      </form>
    );
  if (d.cmd === "yesno")
    return (
      <div>
        <p className="dialog-text">{plainText(d.text)}</p>
        <div className="dialog-actions">
          {cancel}
          <Button
            disabled={busy}
            variant={
              /удал|сброс|полный|отключ/i.test(d.title || "")
                ? "destructive"
                : "default"
            }
            autoFocus={!d.defaultno}
            onClick={() => void answer(0)}
          >
            {d.yes || "Да"}
          </Button>
        </div>
      </div>
    );
  if (d.cmd === "msg" || d.cmd === "text")
    return (
      <div>
        {d.cmd === "text" ? (
          <pre className="native-text">{plainText(d.text)}</pre>
        ) : (
          <p className="dialog-text">{plainText(d.text)}</p>
        )}
        {d.copy?.map(([label, val]) => (
          <Button
            key={label}
            variant="outline"
            size="sm"
            className="mr-2 mt-2"
            onClick={() => {
              void navigator.clipboard
                .writeText(val)
                .then(() => setCopied(label))
                .catch(() => setCopied(""));
            }}
          >
            {copied === label ? <Check /> : <Copy />}
            {label}
          </Button>
        ))}
        <div className="dialog-actions">
          <Button disabled={busy} onClick={() => void answer(0)}>
            {d.ok || "Продолжить"}
          </Button>
        </div>
      </div>
    );
  return (
    <div className="error-box">
      Неизвестный тип диалога: {d.cmd}.{" "}
      <Button variant="outline" onClick={() => void answer(1)}>
        Назад
      </Button>
    </div>
  );
}
