import { describe, expect, it } from "vitest";

import { formatDate } from "../webhooks/formato";

describe("formatDate", () => {
  it.each([null, undefined, "", "no-es-una-fecha"])("%s se pinta como guion, no «Invalid Date»", (valor) => {
    expect(formatDate(valor)).toBe("—");
  });

  it("una fecha válida sí se formatea", () => {
    expect(formatDate("2026-09-06T10:30:00Z")).not.toBe("—");
  });
});
