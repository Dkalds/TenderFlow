import { describe, expect, it } from "vitest";

import { FORMATO_LABEL, FORMATO_VALUES, esFormatoConocido, formatDate } from "../webhooks/formato";

describe("formatos de webhook", () => {
  it("son los tres del contrato, cada uno con su etiqueta", () => {
    // Si el backend añade uno, esto obliga a decidir su etiqueta en vez de
    // pintarlo con su nombre técnico.
    expect([...FORMATO_VALUES]).toEqual(["json", "slack_blocks", "teams_adaptive_card"]);
    expect(Object.keys(FORMATO_LABEL)).toEqual([...FORMATO_VALUES]);
    expect(Object.values(FORMATO_LABEL).every(Boolean)).toBe(true);
  });

  it.each([...FORMATO_VALUES])("esFormatoConocido acepta %s", (value) => {
    expect(esFormatoConocido(value)).toBe(true);
  });

  it.each(["", "JSON", "slack", "discord_embed"])("esFormatoConocido rechaza «%s»", (value) => {
    expect(esFormatoConocido(value)).toBe(false);
  });
});

describe("formatDate", () => {
  it.each([null, undefined, "", "no-es-una-fecha"])("%s se pinta como guion, no «Invalid Date»", (valor) => {
    expect(formatDate(valor)).toBe("—");
  });

  it("una fecha válida sí se formatea", () => {
    expect(formatDate("2026-09-06T10:30:00Z")).not.toBe("—");
  });
});
