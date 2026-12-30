/** El CSV del cuadro lleva las cifras que mandó la API, no otras. */
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api-types";
import { filasDelCuadro } from "../_lib/exportar-cuadro";

const CUADRO = {
  organization_id: 21,
  periodo_desde: "2025-10-09T00:00:00Z",
  n_minimo: 5,
  cierres: 12,
  cierres_historico: 30,
  perdidas: 7,
  desiertas: 2,
  retiradas: 1,
  preventa: {
    oportunidades: 5,
    decisiones: 2,
    horas_hasta_decision: null,
    horas: 0,
    con_horas: 1,
    coste_eur: 54.75,
    con_coste: 2,
    ganadas: 0,
    con_margen: 0,
    margen_ejecucion_eur: null,
    saldo_eur: null,
  },
  pendientes_resultado: 4,
  tarjetas: [
    {
      clave: "tasa_exito",
      etiqueta: "Tasa de éxito",
      valor: 0.416,
      unidad: "pct",
      n: 12,
      n_anterior: 9,
      anterior: 0.3,
      nota: null,
    },
    { clave: "ciclo_dias", etiqueta: "Ciclo", valor: null, unidad: "dias", n: 2, nota: "Sin base: 2 cierre(s)." },
  ],
  cortes: [
    {
      clave: "organo",
      titulo: "Órgano",
      filas: [{ clave: "Soria", valor: 0.8, n: 10, intervalo_bajo: 0.49, intervalo_alto: 0.94 }],
      filas_sin_base: [{ clave: "Segovia", valor: null, n: 1 }],
    },
  ],
} as unknown as Schemas["CuadroDireccion"];

describe("filasDelCuadro", () => {
  const filas = filasDelCuadro(CUADRO);
  const fila = (concepto: string) => filas.find((candidata) => candidata[1] === concepto);

  it("cada cifra va con su n, su comparación y su margen", () => {
    expect(fila("Tasa de éxito")).toEqual([
      "Cifras",
      "Tasa de éxito",
      41.6,
      "%",
      12,
      30,
      9,
      undefined,
      undefined,
      null,
    ]);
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

  it("todas las filas tienen las columnas de la cabecera", () => {
    expect(new Set(filas.map((candidata) => candidata.length))).toEqual(new Set([10]));
  });
});
