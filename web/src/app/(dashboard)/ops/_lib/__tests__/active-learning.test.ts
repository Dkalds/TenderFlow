/**
 * La selección de familias y fabricantes: una lista ordenada por expediente,
 * cuya primera etiqueta es la principal (`tecnologia`) y el resto las secundarias.
 */
import { describe, expect, it } from "vitest";
import { respuestaDeContrato } from "@/test/contrato";
import {
  alternarEtiqueta,
  hacerPrincipal,
  leerModeloActivo,
  seleccionInicial,
  type QueueItem,
} from "../active-learning";

const ITEM: QueueItem = {
  ...respuestaDeContrato("/api/v1/feedback/queue").items[0],
  llm: { es_ti: true, confianza_es_ti: 0.9, familias: ["DESARROLLO", "SAP"], sin_evidencia: false },
};

describe("seleccionInicial", () => {
  it("arranca con la propuesta del LLM, en su orden, y editarla no toca la propuesta", () => {
    const seleccion = seleccionInicial(ITEM);
    expect(seleccion).toEqual(["DESARROLLO", "SAP"]);
    seleccion.push("ERP");
    expect(ITEM.llm?.familias).toEqual(["DESARROLLO", "SAP"]);
  });

  it("sin propuesta arranca vacía", () => {
    expect(seleccionInicial({ ...ITEM, llm: null })).toEqual([]);
    expect(seleccionInicial(undefined)).toEqual([]);
  });
});

it.each([
  ["añade al final una etiqueta que no estaba", ["DESARROLLO"], "CLOUD_INFRA", ["DESARROLLO", "CLOUD_INFRA"]],
  ["quita la principal, y la siguiente pasa a serlo", ["DESARROLLO", "SAP"], "DESARROLLO", ["SAP"]],
  ["en una selección vacía, la primera es la principal", [], "GIS", ["GIS"]],
])("alternarEtiqueta: %s", (_caso, seleccion, codigo, esperada) => {
  expect(alternarEtiqueta(seleccion, codigo)).toEqual(esperada);
});

it.each([
  ["adelanta una que estaba, sin perder las demás", ["DESARROLLO", "SAP"], "SAP", ["SAP", "DESARROLLO"]],
  ["pone delante una que no estaba", ["DESARROLLO"], "ERP", ["ERP", "DESARROLLO"]],
  ["quita la que ya era principal", ["DESARROLLO", "SAP"], "DESARROLLO", ["SAP"]],
])("hacerPrincipal: %s", (_caso, seleccion, codigo, esperada) => {
  expect(hacerPrincipal(seleccion, codigo)).toEqual(esperada);
});

describe("leerModeloActivo", () => {
  it("toma la versión activa y se queda con las métricas numéricas", () => {
    expect(
      leerModeloActivo({
        id: 1,
        name: "sap_classifier",
        version: 3,
        path: "models/sap_v3.joblib",
        sha256: "abc",
        trained_at: "2026-10-01",
        is_active: 1,
        metrics: { f1: 0.8, nota: "x" },
      }),
    ).toEqual({ version: 3, trained_at: "2026-10-01", metrics: { f1: 0.8 }, trained_on_n_feedbacks: null });
  });

  it.each([null, undefined])("sin modelo activo (%s) no hay modelo", (activo) => {
    expect(leerModeloActivo(activo)).toBeNull();
  });
});
