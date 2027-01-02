import { describe, it, expect } from "vitest";
import { chartClickField } from "@/lib/chart-interaction";

describe("chartClickField", () => {
  it.each([
    [{ name: "Madrid" }, "Madrid"],
    [{ payload: { name: "Barcelona" } }, "Barcelona"],
    [{ name: "root", payload: { name: "inner" } }, "inner"],
    [{ name: "root", payload: { other: "x" } }, "root"],
    [{ other: "x" }, undefined],
    [{ name: 42 }, undefined],
    [{ name: {} }, undefined],
    [null, undefined],
    [undefined, undefined],
    ["string", undefined],
  ])("de %j saca %s", (arg, esperado) => {
    expect(chartClickField(arg, "name")).toBe(esperado);
  });
});
