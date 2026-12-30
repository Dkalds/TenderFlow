/**
 * Consulta y mezcla (`_hooks/detalle-table-model.ts`): qué `sort` se manda al
 * backend, cuándo se ordena en cliente y cómo se pega el scoring a la página.
 */
import { describe, it, expect } from "vitest";
import {
  buildQueryParams,
  buildScoreMap,
  conTotalConocido,
  conjuntoDelListado,
  mergeRows,
} from "../_hooks/detalle-table-model";
import { cierreParams } from "../_hooks/use-cierre-recorte";
import { PAGINATION, row } from "./detalle-fixtures";

const params = (cambios: Partial<Parameters<typeof buildQueryParams>[0]> = {}) =>
  buildQueryParams({ filterParams: { ccaa: "MD" }, pagination: PAGINATION, sorting: [], ...cambios });
const pagina = (pageIndex: number) => ({ pageIndex, pageSize: 25 });

describe("buildQueryParams", () => {
  it("la página es un cursor, y el total (un COUNT(*) sobre el histórico) sólo se pide en la primera", () => {
    expect(params()).toEqual({ ccaa: "MD", limit: "25", with_total: "true" });
    expect(params({ cursor: null })).toEqual({ ccaa: "MD", limit: "25", with_total: "true" });
    expect(params({ pagination: pagina(3), cursor: "abc" })).toEqual({ ccaa: "MD", limit: "25", cursor: "abc" });
  });

  it.each([
    ["importe", false, "importe"],
    ["importe", true, "-importe"],
    // La fecha invierte el default del backend: descendente va sin `-`.
    ["fecha_publicacion", true, "fecha_publicacion"],
    ["fecha_publicacion", false, "-fecha_publicacion"],
    // El backend no ordena por `ccaa`: mandarlo sería un 422.
    ["ccaa", true, undefined],
  ])("ordenar por %s con desc=%s manda sort=%s", (id, desc, sort) => {
    expect(params({ sorting: [{ id, desc }] }).sort).toBe(sort);
  });

  it("los filtros, el recorte de cierre incluido, viajan sin pisar la paginación", () => {
    const filterParams = { q: "sap", limit: "999", ...cierreParams(null, "2026-08-27") };
    const esperados = { q: "sap", limit: "25", cierre_hasta: "2026-08-27" };
    expect(params({ filterParams, pagination: pagina(1) })).toMatchObject(esperados);
  });
});

const puntuada = (id_externo: string, score: number) => ({ id_externo, score, band: "alta", desglose: { x: 1 } });

describe("buildScoreMap", () => {
  it("indexa por id_externo", () => {
    const map = buildScoreMap({ opportunities: [puntuada("A", 80), puntuada("B", 20)] });
    expect(map.get("A")?.score).toBe(80);
    expect(map.size).toBe(2);
  });

  it.each([[undefined], [{ opportunities: [] }], [{}]])("tolera %j", (respuesta) => {
    expect(buildScoreMap(respuesta).size).toBe(0);
  });
});

describe("mergeRows", () => {
  const mezclar = (items: ReturnType<typeof row>[], cambios: Partial<Parameters<typeof mergeRows>[0]> = {}) =>
    mergeRows({ items, scoreMap: buildScoreMap({ opportunities: [puntuada("A", 91)] }), lastViewed: 0, ...cambios });

  it("adjunta score y banda solo a las filas con scoring", () => {
    const [a, b] = mezclar([row({ id_externo: "A" }), row({ id_externo: "B" })]);
    expect(a).toMatchObject({ score: 91, band: "alta" });
    expect(b.score).toBeUndefined();
  });

  it("marca como nueva solo la publicada después de la última visita, y nunca una sin fecha", () => {
    const filas = [
      row({ id_externo: "nueva", fecha_publicacion: "2026-02-01" }),
      row({ id_externo: "vieja", fecha_publicacion: "2025-12-01" }),
      row({ id_externo: "sin-fecha" }),
    ];
    const lastViewed = new Date("2026-01-10").getTime();
    expect(mezclar(filas, { lastViewed }).map((r) => r.isNew)).toEqual([true, false, false]);
  });

  it("no reordena cuando el orden lo hizo el servidor", () => {
    const filas = [row({ id_externo: "B", importe: 2 }), row({ id_externo: "A", importe: 1 })];
    const merged = mezclar(filas, { activeSort: { id: "importe", desc: false } });
    expect(merged.map((r) => r.id_externo)).toEqual(["B", "A"]);
  });

  it.each([
    ["ascendente", false, ["Madrid", "Aragón", "Galicia"], ["Aragón", "Galicia", "Madrid"]],
    ["descendente", true, ["Aragón", "Madrid", "Galicia"], ["Madrid", "Galicia", "Aragón"]],
    // Con dos valores: con uno solo, invertir la comparación no movería nada.
    ["los nulos, al final en ascendente", false, [null, "Aragón", null, "Madrid"], ["Aragón", "Madrid", null, null]],
    ["y también en descendente", true, [null, "Aragón", null, "Madrid"], ["Madrid", "Aragón", null, null]],
    ["sin contar acentos ni mayúsculas", false, ["árbol", "Ana"], ["Ana", "árbol"]],
  ])("ordena en cliente lo que el backend no cubre: %s", (_, desc, entrada, salida) => {
    const filas = entrada.map((ccaa, i) => row({ id_externo: String(i), ccaa }));
    expect(mezclar(filas, { activeSort: { id: "ccaa", desc } }).map((r) => r.ccaa)).toEqual(salida);
  });

  it("compara números como números: 9 va antes que 80", () => {
    const merged = mezclar([row({ id_externo: "B" }), row({ id_externo: "A" })], {
      scoreMap: buildScoreMap({ opportunities: [puntuada("A", 9), puntuada("B", 80)] }),
      activeSort: { id: "score", desc: false },
    });
    expect(merged.map((r) => r.score)).toEqual([9, 80]);
  });

  it("devuelve lista vacía sin items", () => {
    expect(mezclar([])).toEqual([]);
  });
});

describe("conjuntoDelListado", () => {
  const base = conjuntoDelListado(params());

  it("las páginas de un mismo listado comparten conjunto, sin depender del orden de los parámetros", () => {
    expect(conjuntoDelListado(params({ pagination: pagina(2), cursor: "c2" }))).toBe(base);
    expect(conjuntoDelListado({ a: "1", b: "2" })).toBe(conjuntoDelListado({ b: "2", a: "1" }));
  });

  it("otros filtros u otro orden son otro conjunto", () => {
    expect(conjuntoDelListado(params({ filterParams: { ccaa: "CT" } }))).not.toBe(base);
    expect(conjuntoDelListado(params({ sorting: [{ id: "importe", desc: false }] }))).not.toBe(base);
  });
});

describe("conTotalConocido", () => {
  const conocido = { conjunto: "A", total: 812 };

  it.each([
    ["respeta el total que trae la primera página", 5, "A", false, 5],
    ["completa las páginas siguientes con el total de su conjunto", null, "A", false, 812],
    ["también si la respuesta no trae el campo", undefined, "A", false, 812],
    ["no pega a una respuesta real el total de otro conjunto", null, "B", false, null],
    // Mientras llega un filtro nuevo se sigue viendo la página anterior, con su «de N».
    ["sobre datos de relleno conserva el que tenían", null, "B", true, 812],
  ])("%s", (_, total, conjunto, esRelleno, esperado) => {
    expect(conTotalConocido({ total }, conjunto, conocido, esRelleno)?.total).toBe(esperado);
  });

  it("sin nada que completar devuelve la misma página", () => {
    const sinTotal = { total: null };
    expect(conTotalConocido(sinTotal, "A", null, false)).toBe(sinTotal);
    expect(conTotalConocido(undefined, "A", conocido, false)).toBeUndefined();
  });
});
