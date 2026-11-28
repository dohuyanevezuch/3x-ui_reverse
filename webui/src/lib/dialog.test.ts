import { describe, expect, it } from "vitest";
import { dialogItems, initialSelection, plainText, apiBase } from "./dialog";
describe("native dialog transport", () => {
  it("preserves identifiers and ON state from Bash flat triples", () => {
    const dialog = {
      cmd: "check",
      items: ["a", "Первый", "ON", "b", "Второй", "OFF"],
    };
    expect(dialogItems(dialog)).toEqual([
      { id: "a", label: "Первый", on: true },
      { id: "b", label: "Второй", on: false },
    ]);
    expect(initialSelection(dialog)).toEqual(["a"]);
  });
  it("keeps menu section headings separate from selectable identifiers", () => {
    expect(
      dialogItems({
        cmd: "menu",
        items: ["#1", "Сервисы", "01", "Перезапуск"],
      }),
    ).toEqual([
      { id: "#1", label: "Сервисы", on: false },
      { id: "01", label: "Перезапуск", on: false },
    ]);
  });
  it("renders legacy markup as text, never HTML", () => {
    expect(plainText("{red}Ошибка{/} <script>alert(1)</script>")).toBe(
      "Ошибка <script>alert(1)</script>",
    );
  });
  it("keeps API below the runtime random path", () => {
    expect(apiBase("/secret-admin/")).toBe("/secret-admin/api/");
    expect(apiBase("/secret-admin")).toBe("/secret-admin/api/");
    expect(apiBase("/")).toBe("/api/");
  });
});
