import { describe, expect, it } from "vitest";
import { PLAZOS } from "@/lib/plazo-licitaciones";
import { DE_ENTRADA } from "../entrada";
import {
  conPlazo,
  consultaDe,
  escribirEstado,
  estadoDeConsulta,
  estadoDeVista,
  leerEstado,
  loQueAplica,
  paramsComunes,
  vistaDeEstado,
} from "../estado";
import { pasa, puestos, type Fila } from "../filtros";
import { ordenar } from "../orden";
import { alPulsarVista, vistasDe, vistaSobre } from "../vistas";
import { fila, FILAS, HOY, ids, rotulo } from "./fixtures";

const LLENA =
  "tecnologia=SAP%2CORACLE&sin_ccaa=Catalu%C3%B1a&importe_min=100000&score_min=75&orden=importe.desc%2Ccierre&grupo=cierre&cols=organo%2Cimporte";

const DE_CERRADAS = { orden: DE_ENTRADA.cerradas.orden, columnas: DE_ENTRADA.cerradas.columnas };

const COMUNIDAD_DE = new Map([
  ["Barcelona", "Cataluña"],
  ["Huesca", "Aragón"],
]);

describe("la vista en la URL", () => {
  it("la pantalla sin tocar no escribe nada", () => {
    const inicial = leerEstado(() => null);
    const { orden, columnas } = DE_ENTRADA.abiertas;
    expect(inicial).toMatchObject({ plazo: "abiertas", orden, grupo: null, columnas });
    expect(consultaDe(inicial)).toBe("");
  });

  it.each(PLAZOS.slice(1))("con las %s, lo único que dice es eso", (plazo) => {
    const { orden, columnas } = DE_ENTRADA[plazo];
    const estado = estadoDeConsulta(`plazo=${plazo}`);
    expect(estado).toMatchObject({ plazo, orden, columnas });
    expect(consultaDe(estado)).toBe(`plazo=${plazo}`);
  });

  it("los enlaces de antes y los filtros que no cumple ninguna abierta enseñan también las cerradas", () => {
    expect(consultaDe(estadoDeConsulta("historico=1&q=erp"))).toBe("q=erp&plazo=todas");
    // Lo que ya se deduce de los filtros no se escribe; lo que los contradice, sí.
    expect(consultaDe(estadoDeConsulta("estado=ADJ"))).toBe("estado=ADJ");
    expect(estadoDeConsulta("estado=ADJ").plazo).toBe("todas");
    expect(consultaDe(conPlazo(estadoDeConsulta("estado=ADJ"), "abiertas", HOY))).toBe("estado=ADJ&plazo=abiertas");
  });

  it("al cambiar de plazo, lo que se ha tocado se queda y lo demás es lo de entrada del nuevo", () => {
    const tocada = estadoDeConsulta("ccaa=Madrid&orden=importe.desc");
    const cerradas = conPlazo(tocada, "cerradas", HOY);
    expect(consultaDe(cerradas)).toBe("ccaa=Madrid&plazo=cerradas&orden=importe.desc");
    expect(cerradas.columnas).toEqual(DE_ENTRADA.cerradas.columnas);
    expect(consultaDe(conPlazo(cerradas, "abiertas", HOY))).toBe(consultaDe(tocada));
  });

  it("«que cierren desde hoy», con lo que enlazan otras pantallas, no se lleva a las cerradas", () => {
    const delResumen = estadoDeConsulta("ccaa=Madrid&cierre_desde=2026-12-31");
    expect(consultaDe(conPlazo(delResumen, "cerradas", HOY))).toBe("ccaa=Madrid&plazo=cerradas");
    expect(consultaDe(conPlazo(delResumen, "todas", HOY))).toBe("ccaa=Madrid&plazo=todas");
    // Lo que sí acota se queda: un día por venir, y el que se acaba de pedir.
    const porVenir = estadoDeConsulta("cierre_desde=2027-01-08");
    expect(consultaDe(conPlazo(porVenir, "todas", HOY))).toBe("cierre_desde=2027-01-08&plazo=todas");
    const { filtros } = estadoDeConsulta("cierre_desde=2025-01-01");
    expect(consultaDe(conPlazo(delResumen, "cerradas", HOY, filtros))).toBe("cierre_desde=2025-01-01&plazo=cerradas");
    // «Cerradas hoy» empieza el mismo día que lo heredado, y no es lo heredado.
    const hoyMismo = estadoDeConsulta("cierre_desde=2026-12-31&cierre_hasta=2026-12-31").filtros;
    expect(consultaDe(conPlazo(delResumen, "cerradas", HOY, hoyMismo))).toBe(
      "cierre_desde=2026-12-31&cierre_hasta=2026-12-31&plazo=cerradas",
    );
    // Entre las cerradas, «desde marzo» es un filtro como otro.
    expect(consultaDe(conPlazo(estadoDeConsulta("cierre_desde=2026-03-01&plazo=cerradas"), "todas", HOY))).toBe(
      "cierre_desde=2026-03-01&plazo=todas",
    );
  });

  it("lo que no traen las que se enseñan no cuenta, pero sigue en la URL para al volver", () => {
    const conScore = estadoDeConsulta("plazo=cerradas&orden=score.desc,importe&grupo=score&cols=score,organo");
    expect(loQueAplica(conScore)).toMatchObject({
      orden: [{ por: "importe", desc: false }],
      grupo: null,
      columnas: ["organo"],
    });
    expect(consultaDe(conPlazo(conScore, "abiertas", HOY))).toBe(
      new URLSearchParams("orden=score.desc,importe&grupo=score&cols=score,organo").toString(),
    );
    // Si no queda ninguna, las de entrada; si se quitaron todas, solo el título.
    expect(loQueAplica(estadoDeConsulta("plazo=cerradas&orden=score&cols=score"))).toMatchObject(DE_CERRADAS);
    expect(loQueAplica(estadoDeConsulta("plazo=cerradas&cols=titulo")).columnas).toEqual([]);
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
    ["ccaa=Cataluña", { ccaa: "Cataluña" }],
    ["provincia=Barcelona", { provincia: "Barcelona" }],
    ["ccaa=Cataluña&provincia=Barcelona", { ccaa: "Cataluña", provincia: "Barcelona" }],
    // El resto de la API exige las dos cosas a la vez: con las provincias basta…
    ["ccaa=Cataluña&provincia=Barcelona,Huesca", { provincia: "Barcelona,Huesca" }],
    // …y si no se puede decir lo mismo, de más, nunca de menos.
    ["ccaa=Madrid&provincia=Barcelona", { ccaa: "Madrid,Cataluña" }],
  ])("el lugar que viaja deja dentro todo lo que se veía: «%s»", (consulta, comunes) => {
    expect(paramsComunes(estadoDeConsulta(consulta).filtros, COMUNIDAD_DE)).toEqual(comunes);
  });
});

describe("vistas guardadas", () => {
  it("guarda y abre la vista entera, y deja el ámbito para las demás pantallas", () => {
    const json = vistaDeEstado(estadoDeConsulta(LLENA), COMUNIDAD_DE);
    expect(JSON.parse(json)).toMatchObject({ tecnologias: ["SAP", "ORACLE"], ccaas: [], importeMin: 100_000 });
    expect(consultaDe(estadoDeVista(json)!)).toBe(consultaDe(estadoDeConsulta(LLENA)));
  });

  it("la de las cerradas vuelve a las cerradas, y a las demás pantallas les dice que no son solo las abiertas", () => {
    const json = vistaDeEstado(estadoDeConsulta("plazo=cerradas&adjudicatario=Uno"), COMUNIDAD_DE);
    expect(JSON.parse(json)).toMatchObject({ soloAbiertas: false });
    expect(estadoDeVista(json)).toMatchObject({ plazo: "cerradas" });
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

  describe("marcos y SDA", () => {
    const delOrgano = { sistema_contratacion: "sda", negocio_del_organo: { contratos: 3, importe: 9e6 } } as const;
    const marcos = (filas: readonly Fila[]) => vistasDe(filas, HOY).find(({ nombre }) => nombre === "Marcos y SDA");
    const pulsarla = (filas: readonly Fila[], estado = inicial) => ({
      ...estado,
      ...alPulsarVista(marcos(filas)!, estado),
    });
    const ENLAZADO = fila("e", {
      sistema_contratacion: "marco",
      negocio_enlazado: { contratos: 1, importe: 2e4 },
    });

    it("deja los dos, lo que más genera arriba y sus cifras a la vista; al quitarla, todo vuelve", () => {
      const puesta = pulsarla([fila("s", delOrgano)], estadoDeConsulta("ccaa=Madrid"));
      expect(decodeURIComponent(consultaDe(puesta))).toBe(
        "ccaa=Madrid&sistema=marco,sda&orden=basados_organo.desc&cols=sistema,basados_organo,cierre,score",
      );
      expect(consultaDe(pulsarla([fila("s", delOrgano)], puesta))).toBe("ccaa=Madrid");
      // El orden que se ha cambiado después se queda.
      const porCierre = { ...puesta, orden: [{ por: "cierre", desc: false }] as const };
      expect(consultaDe(pulsarla([fila("s", delOrgano)], porCierre))).toBe("ccaa=Madrid&orden=cierre");
    });

    it("lo enlazado manda sobre lo del órgano, y solo ocupa columna si hay alguno", () => {
      const filas = [fila("s", delOrgano), ENLAZADO, fila("n", { sistema_contratacion: "sda" })];
      const { orden, columnas } = pulsarla(filas);
      expect(columnas).toEqual(["sistema", "basados", "basados_organo", "cierre", "score"]);
      expect(ids(ordenar(filas, orden, rotulo))).toBe("esn");
    });

    it("sin ninguno en plazo no se ofrece", () => {
      expect(marcos([fila("x", { sistema_contratacion: "basado_sda" })])).toBeUndefined();
    });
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

  it("las cerradas tienen las suyas, que miran cómo acabaron", () => {
    const [recientes, , solas] = vistasDe([], HOY, "cerradas");
    const con = (vista: typeof recientes) => vistaSobre(vista, inicial.filtros).deja;
    const ganada = fila("g", { fecha_adjudicacion: "2026-12-10", n_ofertas: 1 });
    const antigua = fila("h", { fecha_adjudicacion: "2026-10-10", n_ofertas: 3 });
    for (const vista of [recientes, solas]) {
      expect([ganada, antigua].map((f) => pasa(f, con(vista)))).toEqual([true, false]);
    }
    expect(vistasDe(FILAS, HOY, "todas").map(({ nombre }) => nombre)).toEqual([
      "Publicadas en 7 días",
      "De 1 M € o más",
    ]);
  });

  it("«De 1 M € o más» no arrastra las que no publican importe", () => {
    const pequenas = estadoDeConsulta("importe_max=500000&sin_importe=1");
    expect(consultaDe(pulsar(1, pequenas))).toBe("importe_min=1000000");
  });
});
