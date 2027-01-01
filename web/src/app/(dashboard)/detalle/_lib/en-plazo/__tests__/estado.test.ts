import { describe, expect, it } from "vitest";
import {
  avisoDeCerradas,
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
import { vistasDe, vistaSobre } from "../vistas";
import { fila, FILAS, HOY } from "./fixtures";

const LLENA =
  "tecnologia=SAP%2CORACLE&sin_ccaa=Catalu%C3%B1a&importe_min=100000&score_min=75&orden=importe.desc%2Ccierre&grupo=cierre&cols=organo%2Cimporte";

const COMUNIDAD_DE = new Map([
  ["Barcelona", "Cataluña"],
  ["Huesca", "Aragón"],
]);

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
    expect(paramsComunes(estadoDeConsulta(LLENA).filtros, COMUNIDAD_DE)).toEqual({
      tecnologia: "SAP,ORACLE",
      importe_min: "100000",
    });
  });

  it.each([
    ["ccaa=Cataluña", { ccaa: "Cataluña" }, null],
    ["provincia=Barcelona", { provincia: "Barcelona" }, null],
    ["ccaa=Cataluña&provincia=Barcelona", { ccaa: "Cataluña", provincia: "Barcelona" }, null],
    // El resto de la API exige las dos cosas a la vez: con las provincias basta…
    ["ccaa=Cataluña&provincia=Barcelona,Huesca", { provincia: "Barcelona,Huesca" }, null],
    // …y si no se puede decir lo mismo, de más y avisando, nunca de menos.
    ["ccaa=Madrid&provincia=Barcelona", { ccaa: "Madrid,Cataluña" }, "provincia"],
  ])("el lugar que viaja deja dentro todo lo que se veía: «%s»", (consulta, comunes, perdido) => {
    const { filtros } = estadoDeConsulta(consulta);
    expect(paramsComunes(filtros, COMUNIDAD_DE)).toEqual(comunes);
    expect(avisoDeCerradas(filtros, COMUNIDAD_DE)).toBe(
      perdido && `En las cerradas no se aplica el filtro de ${perdido}.`,
    );
  });

  it.each([
    [LLENA, "exclusiones ni Score"],
    ["organo=Mutua&score_min=60&score_max=75", "órgano ni Score"],
    ["q=erp&etiqueta=7", "etiqueta"],
    // Ninguno se abrevia: el aviso está para decir cuáles son.
    [
      "tipo=2&organo=Mutua&vacios=ccaa&importe_min=5000&sin_importe=1&cierre_hasta=2027-01-20",
      "órgano, tipo de contrato, cierre, «sin dato» ni «sin importe»",
    ],
  ])("y al pasar a las cerradas se dice lo que no: «%s»", (consulta, perdido) => {
    expect(avisoDeCerradas(estadoDeConsulta(consulta).filtros, COMUNIDAD_DE)).toBe(
      `En las cerradas no se aplica el filtro de ${perdido}.`,
    );
  });

  it("si no se pierde nada, no avisa", () => {
    const { filtros } = estadoDeConsulta("tecnologia=SAP&importe_min=5000&q=erp&orden=cierre");
    expect(avisoDeCerradas(filtros, COMUNIDAD_DE)).toBeNull();
  });
});

describe("vistas guardadas", () => {
  it("guarda y abre la vista entera, y deja el ámbito para las demás pantallas", () => {
    const json = vistaDeEstado(estadoDeConsulta(LLENA), COMUNIDAD_DE);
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
  const inicial = estadoDeConsulta("");
  const VISTAS = vistasDe(FILAS, HOY);
  const pulsar = (i: number, estado = inicial) => ({
    ...estado,
    filtros: vistaSobre(VISTAS[i], estado.filtros).deja,
  });
  const puestas = (estado = inicial) =>
    VISTAS.filter((vista) => vistaSobre(vista, estado.filtros).puesta).map(({ nombre }) => nombre);

  it("cada una se reconoce a sí misma y a ninguna otra", () => {
    VISTAS.forEach(({ nombre }, i) => expect(puestas(pulsar(i))).toEqual([nombre]));
  });

  it("se suman a lo que hubiera, y pulsada otra vez quita solo lo suyo", () => {
    const madrid = estadoDeConsulta("ccaa=Madrid&cierre_hasta=2027-03-01");
    const semana = pulsar(0, madrid);
    expect(consultaDe(semana)).toBe("ccaa=Madrid&cierre_hasta=2027-01-07");
    const grandes = pulsar(1, semana);
    expect(puestas(grandes)).toEqual(["Cierran en 7 días", "De 1 M € o más"]);
    expect(consultaDe(pulsar(0, grandes))).toBe("ccaa=Madrid&importe_min=1000000");
  });

  it("la del Score pide lo más exigente que cumple alguna, y sin ninguna que llegue no se ofrece", () => {
    const delScore = (score: number | null) => vistasDe([fila("x", { score })], HOY)[2]?.nombre;
    expect([80, 62, 50, 49, null].map(delScore)).toEqual([
      "Score de 75 o más",
      "Score de 60 o más",
      "Score de 50 o más",
      undefined,
      undefined,
    ]);
  });

  it("«De 1 M € o más» no arrastra las que no publican importe", () => {
    const pequenas = estadoDeConsulta("importe_max=500000&sin_importe=1");
    expect(consultaDe(pulsar(1, pequenas))).toBe("importe_min=1000000");
  });
});
