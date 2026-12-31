import { describe, expect, it } from "vitest";
import {
  COLUMNAS_INICIALES,
  consultaDe,
  escribirEstado,
  estadoDeConsulta,
  estadoDeVista,
  leerEstado,
  paramsComunes,
  vistaDeEstado,
} from "../estado";
import { puestos } from "../filtros";
import { ORDEN_INICIAL } from "../orden";
import { mismosFiltros, VISTAS } from "../vistas";
import { HOY } from "./fixtures";

const LLENA =
  "tecnologia=SAP%2CORACLE&sin_ccaa=Catalu%C3%B1a&importe_min=100000&score_min=75&orden=importe.desc%2Ccierre&grupo=cierre&cols=organo%2Cimporte";

describe("la vista en la URL", () => {
  it("la pantalla sin tocar no escribe nada", () => {
    const inicial = leerEstado(() => null);
    expect(inicial).toMatchObject({ orden: ORDEN_INICIAL, grupo: null, columnas: COLUMNAS_INICIALES });
    expect(consultaDe(inicial)).toBe("");
  });

  it("ida y vuelta: filtros, exclusiones, orden, grupo y columnas", () => {
    const estado = estadoDeConsulta(LLENA);
    expect(estado.columnas).toEqual(["organo", "importe"]);
    expect(puestos(estado.filtros)).toHaveLength(4);
    expect(new URLSearchParams(consultaDe(estado))).toEqual(new URLSearchParams(LLENA));
  });

  it("sin ninguna columna más que el título también se puede enlazar", () => {
    const { cols } = escribirEstado({ ...leerEstado(() => null), columnas: [] });
    expect(cols).toBe("titulo");
    expect(leerEstado((p) => (p === "cols" ? cols : null)).columnas).toEqual([]);
  });

  it("ignora las columnas que no existen y las repetidas", () => {
    expect(estadoDeConsulta("cols=importe,nada,importe").columnas).toEqual(["importe"]);
  });

  it("al resto de la API solo viaja lo que entiende", () => {
    expect(paramsComunes(estadoDeConsulta(LLENA).filtros)).toEqual({
      tecnologia: "SAP,ORACLE",
      importe_min: "100000",
    });
  });
});

describe("vistas guardadas", () => {
  it("guarda y abre la vista entera, y deja el ámbito para las demás pantallas", () => {
    const json = vistaDeEstado(estadoDeConsulta(LLENA));
    expect(JSON.parse(json)).toMatchObject({ tecnologias: ["SAP", "ORACLE"], ccaas: [], importeMin: 100_000 });
    expect(consultaDe(estadoDeVista(json)!)).toBe(consultaDe(estadoDeConsulta(LLENA)));
  });

  it("abre las de antes, que solo traían el ámbito, y descarta lo que no se entiende", () => {
    const antigua = JSON.stringify({ q: "erp", ccaas: ["Madrid"], importeMin: 5000, soloAbiertas: true });
    expect(consultaDe(estadoDeVista(antigua)!)).toBe("q=erp&ccaa=Madrid&importe_min=5000");
    expect(estadoDeVista("{roto")).toBeNull();
    expect(estadoDeVista("null")).toBeNull();
  });
});

describe("vistas fijas", () => {
  it("cada una se reconoce a sí misma y a ninguna otra", () => {
    for (const vista of VISTAS) {
      const iguales = VISTAS.filter((otra) => mismosFiltros(vista.filtros(HOY), otra.filtros(HOY)));
      expect(iguales.map((v) => v.nombre)).toEqual([vista.nombre]);
    }
  });

  it("«Cierran en 7 días» llega hasta dentro de una semana", () => {
    const estado = { ...leerEstado(() => null), filtros: VISTAS[1].filtros(HOY) };
    expect(consultaDe(estado)).toBe("cierre_hasta=2027-01-07");
  });
});
