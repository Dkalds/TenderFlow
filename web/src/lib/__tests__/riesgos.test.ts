import { describe, expect, it } from "vitest";
import { riesgoLabel } from "../riesgos";

describe("riesgoLabel", () => {
  it.each([
    ["sin_historico_competencia", "Sin histórico de competencia"],
    ["sin_senal_tecnica", "Sin señal técnica"],
    ["sin_importe", "Sin importe publicado"],
    ["fuera_de_rango", "Fuera de tu rango de importe"],
    // Un aviso que el backend estrene antes de tener etiqueta no sale en snake_case.
    ["sin_datos_de_lote", "Sin datos de lote"],
    ["", ""],
    ["_", "_"],
  ])("%j se lee %j", (flag, esperado) => {
    expect(riesgoLabel(flag)).toBe(esperado);
  });
});
