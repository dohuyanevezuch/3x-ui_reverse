import { describe, expect, it } from "vitest";
import { userStatus, userTraffic } from "./entities";

describe("actual manager snapshot records", () => {
  it("uses nested traffic counters from the existing manager", () => {
    expect(
      userTraffic({
        traffic: { up: 1073741824, down: 2147483648 },
        totalGB: 10737418240,
      }),
    ).toBe("3.0 ГБ / 10.0 ГБ");
  });
  it("shows depleted and expired users before the enable flag", () => {
    expect(userStatus({ state: "depleted", enable: false })).toEqual({
      label: "Лимит исчерпан",
      tone: "danger",
    });
    expect(userStatus({ state: "expired", enable: false }).label).toBe(
      "Срок истёк",
    );
  });
  it("distinguishes online users from enabled idle users", () => {
    expect(userStatus({ state: "online" }).label).toBe("В сети");
    expect(userStatus({ state: "idle" }).label).toBe("Не в сети");
  });
});
