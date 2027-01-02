/** El CSV del cuadro lleva las cifras que mandó la API, no otras. */
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api-types";
import { filasDelCuadro } from "../_lib/exportar-cuadro";

const CUADRO = {
  periodo_desde: "2025-10-09T00:00:00Z",
  n_minimo: 5,
  preventa: { horas_hasta_decision: null, horas: 0, con_horas: 1, coste_eur: 54.75, con_coste: 2, saldo_eur: null },
  tarjetas: [
    { etiqueta: "Tasa de éxito", valor: 0.416, unidad: "pct", n: 12, n_anterior: 9, anterior: 0.3, nota: null },
    { etiqueta: "Ciclo", valor: null, unidad: "dias", n: 2, nota: "Sin base: 2 cierre(s)." },
  ],
  cortes: [
    {
      titulo: "Órgano",
      filas: [{ clave: "Soria", valor: 0.8, n: 10, intervalo_bajo: 0.49, intervalo_alto: 0.94 }],
      filas_sin_base: [{ clave: "Segovia", valor: null, n: 1 }],
    },
  ],
  retrospectiva: [
    {
      cliente: "Renfe",
      titulo: "Soporte SAP",
      cerrada: "2026-10-08",
      ganada: false,
      motivo: "precio",
      oferta_eur: 90000,
      preventa_eur: 0,
      saldo_eur: null,
    },
    { cliente: null, titulo: "Portal", cerrada: null, ganada: true, oferta_eur: null, preventa_eur: null },
  ],
} as unknown as Schemas["CuadroDireccion"];

describe("filasDelCuadro", () => {
  const filas = filasDelCuadro(CUADRO);
  const fila = (concepto: string) => filas.find((candidata) => candidata[1] === concepto);

  it("cada cifra va con su n, su comparación y su margen", () => {
    expect(fila("Tasa de éxito")?.slice(0, 7)).toEqual(["Cifras", "Tasa de éxito", 41.6, "%", 12, 30, 9]);
    expect(fila("Tasa de éxito")?.slice(7)).toEqual([undefined, undefined, null]);
    expect(fila("Soria")?.slice(2, 9)).toEqual([80, "%", 10, undefined, undefined, 49, 94]);
  });

  it("lo que no tiene base sale vacío y con el motivo, nunca como cero", () => {
    expect(fila("Horas registradas")?.slice(2, 5)).toEqual([0, "h", 1]);
    expect(fila("Coste registrado")?.slice(2, 5)).toEqual([54.75, "€", 2]);
    expect(fila("Saldo tras preventa")?.[2]).toBeNull();
    expect(fila("Ciclo")?.[2]).toBeNull();
    expect(fila("Ciclo")?.[9]).toBe("Sin base: 2 cierre(s).");
    expect(fila("Segovia")?.[2]).toBeNull();
    expect(fila("Segovia")?.[9]).toBe("Sin base: menos de 5 cierres");
  });

  it("cada cierre lleva su importe y cómo acabó; un gasto de cero sale y uno sin apuntar no", () => {
    const cierres = filas.filter(([bloque]) => String(bloque).startsWith("Cierre a cierre"));
    expect(cierres.map((cierre) => [cierre[0], cierre[1], cierre[2], cierre[9]])).toEqual([
      ["Cierre a cierre · oferta", "Renfe: Soporte SAP", 90000, "Perdida, precio, 2026-10-08"],
      ["Cierre a cierre · preventa", "Renfe: Soporte SAP", 0, undefined],
      ["Cierre a cierre · oferta", "Portal", null, "Ganada, sin fecha"],
    ]);
  });

  it("el año pasado acaba el 31 de diciembre, y cada año lleva su objetivo", () => {
    const objetivo = { anio: 2027, objetivo_eur: 400, ganado_eur: 0, previsto_eur: 90, falta_eur: 310 };
    const delAnio = filasDelCuadro({
      ...CUADRO,
      periodo_desde: "2026-01-01T00:00:00Z",
      periodo_hasta: "2027-01-01T00:00:00Z",
      objetivo,
      anio_anterior: { objetivo: { ...objetivo, anio: 2026, objetivo_eur: 300, ganado_eur: 350 } },
    } as unknown as Schemas["CuadroDireccion"]);
    const periodo = delAnio.filter(([seccion]) => seccion === "Periodo");
    expect(periodo.map((candidata) => candidata[2])).toEqual(["2026-01-01", "2026-12-31"]);
    const objetivos = delAnio.filter(([seccion]) => String(seccion).startsWith("Objetivo de"));
    expect(objetivos.map(([seccion, concepto, valor]) => `${seccion}: ${concepto} ${valor}`)).toEqual([
      "Objetivo de 2027: Objetivo 400",
      "Objetivo de 2027: Ganado 0",
      "Objetivo de 2027: Previsto con el pipeline abierto, ponderado 90",
      "Objetivo de 2027: Falta 310",
      "Objetivo de 2026: Objetivo 300",
      "Objetivo de 2026: Ganado 350",
      "Objetivo de 2026: Falta 310",
    ]);
  });

  it("lleva el previsto de cada mes guardado, con su año", () => {
    const conPrevistos = filasDelCuadro({ ...CUADRO, previstos: [{ mes: "2026-03-01", fin_previsto_eur: 1200 }] });
    expect(conPrevistos).toContainEqual(expect.arrayContaining(["Previsto a fin de 2026", "2026-03", 1200, "€"]));
  });

  it("todas las filas tienen las columnas de la cabecera", () => {
    expect(new Set(filas.map((candidata) => candidata.length))).toEqual(new Set([10]));
  });
});
