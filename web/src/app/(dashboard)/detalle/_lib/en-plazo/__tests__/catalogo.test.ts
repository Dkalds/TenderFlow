import { describe, expect, it } from "vitest";
import { PLAZOS } from "@/lib/plazo-licitaciones";
import { atajosDe } from "../atajos";
import { aplica, COLUMNAS, DIMENSION, DIMENSIONES, MAGNITUD, MAGNITUDES, porFamilias } from "../catalogo";
import { csvDeLista } from "../csv";
import { estadoDeConsulta } from "../estado";
import {
  aFila,
  conSinDato,
  conTramo,
  conValor,
  diaDeNumero,
  diaNumero,
  pasa,
  SIN_DATO,
  SIN_FILTROS,
  type Filtros,
} from "../filtros";
import { escalaDe } from "../escalas";
import { escribirFiltros, leerFiltros, PARAMETROS_FILTROS } from "../filtros-url";
import type { RotuloValor } from "../orden";
import { casillasDe, repartoDe, tramoEntre } from "../repartos";
import { enCorto, enSingular, trozos } from "../titular";
import { COMPLETA, fila, HOY } from "./fixtures";

const catalogos = {
  meta: { tipo_contrato: [], procedimiento: [], tramitacion: [{ codigo: "2", etiqueta: "Urgente" }] },
  gruposCpv: new Map([["722", "Servicios de programación"]]),
} as unknown as Parameters<NonNullable<(typeof DIMENSION)["cpv"]["rotulo"]>>[1];
/** Con los nombres de verdad, menos los que da la API. */
const rotulo: RotuloValor = (d, valor) =>
  valor === SIN_DATO ? DIMENSION[d].sinDato : (DIMENSION[d].rotulo?.(valor, catalogos) ?? valor);

const TODA = aFila(COMPLETA);
const VACIA = fila("v", { estado: null, origen: "", pliegos: undefined });
const filtrosDe = (consulta: string) => estadoDeConsulta(consulta).filtros;

describe("cada columna", () => {
  it.each(DIMENSIONES)("«%s» se filtra por su valor, por los demás y por no traerlo", (d) => {
    const [valor] = TODA.valores[d];
    expect(valor).not.toBe(SIN_DATO);
    const quedan = (filtros: Filtros) => [TODA, VACIA].filter((f) => pasa(f, filtros)).map((f) => f.id);
    expect(quedan(conValor(SIN_FILTROS, d, valor, "solo"))).toEqual(["z"]);
    expect(quedan(conValor(SIN_FILTROS, d, valor, "excluye"))).toEqual(["v"]);
    expect(quedan(conValor(SIN_FILTROS, d, SIN_DATO, "solo"))).toEqual(["v"]);
  });

  describe.each(PLAZOS)("con las %s a la vista", (plazo) => {
    it.each(MAGNITUDES)("«%s» se acota, y su reparto dice lo mismo que el filtro que deja", (m) => {
      const escala = escalaDe(m, HOY, [TODA], String, plazo);
      const { total, sinDato } = repartoDe([TODA, VACIA], SIN_FILTROS, m, escala);
      expect(total.reduce((a, b) => a + b) + sinDato).toBe(2);
      total.forEach((n, i) => {
        const tramo = tramoEntre(escala, i, i);
        expect([i, casillasDe(escala, tramo)]).toEqual([i, [i, i]]);
        const suyas = [TODA, VACIA].filter((f) => pasa(f, conTramo(SIN_FILTROS, m, tramo)));
        expect([i, suyas.length]).toEqual([i, n]);
      });
      for (const [nombre, tramo] of atajosDe(m, HOY, plazo)) {
        const dicho = trozos(conTramo(SIN_FILTROS, m, tramo), rotulo, HOY, undefined, plazo);
        expect([nombre, dicho]).toEqual([nombre, [expect.anything()]]);
      }
    });
  });

  it("todas viajan en la URL y vuelven iguales, sin repetir parámetro", () => {
    let todos = DIMENSIONES.reduce(
      (f, d) => conValor(conValor(f, d, TODA.valores[d][0], "alterna"), d, "otro", "excluye"),
      SIN_FILTROS,
    );
    for (const m of MAGNITUDES) todos = conSinDato(conTramo(todos, m, [1, 20_000]), m, true);
    const params = escribirFiltros(todos);
    expect(new Set(PARAMETROS_FILTROS).size).toBe(PARAMETROS_FILTROS.length);
    expect(Object.keys(params).sort()).toEqual([...PARAMETROS_FILTROS].sort());
    expect(leerFiltros((p) => params[p])).toEqual(todos);
  });

  it("sale en una familia, y solo en una", () => {
    expect(porFamilias([...COLUMNAS, "etiqueta"]).flatMap(({ opciones }) => opciones)).toHaveLength(
      COLUMNAS.length + 1,
    );
  });

  it("sale en el fichero con su nombre, su unidad y un número que se puede sumar", () => {
    const [cabecera, datos] = csvDeLista([TODA], estadoDeConsulta(`cols=${COLUMNAS.join()}`), rotulo).split("\n");
    const celdas = datos.split(";");
    const celda = (nombre: string) => celdas[cabecera.split(";").indexOf(nombre)];
    expect(celda("Valor estimado (€)")).toBe("1500000");
    expect(celda("Contratos basados (€)")).toBe("340000");
    expect(celda("Basados del órgano (€)")).toBe("66640000");
    // Mientras la mediana no valga como cifra, el intervalo: el número suelto no sale del navegador.
    expect(celda("Baja estimada (%)")).toBe("2 a 18");
    expect(celda("Duración (meses)")).toBe("24");
    expect(celda("Lotes")).toBe("3");
    expect(celda("Ofertas esperadas")).toBe("2");
    expect(celda("Certificaciones")).toBe("ENS · ISO 27001 · ISO 9001");
    expect(celda("Inicio del contrato")).toBe("2027-03-01");
    expect(celda("Prórroga")).toBe("Prorrogable");
    expect(celda("Adjudicatario")).toBe("Uno, S.L. · Dos, S.A.");
    expect(celda("Importe adjudicado (€)")).toBe("80000");
    expect(celda("Ofertas")).toBe("4");
  });

  it("los contratos basados sin importe también salen", () => {
    const sinImporte = fila("s", { negocio_enlazado: { contratos: 2, importe: null }, negocio_del_organo: null });
    const datos = csvDeLista([sinImporte], estadoDeConsulta("cols=basados,basados_organo"), rotulo);
    expect(datos).toMatch(/;Sin importe \(2\);;s$/);
  });

  it("la baja estimada sale como cifra solo sin intervalo", () => {
    const conCifra = fila("c", { baja_esperada_pct: 12.5 });
    expect(csvDeLista([conCifra], estadoDeConsulta("cols=baja"), rotulo)).toMatch(/;12,5;c$/);
  });

  it("el Score, lo esperado y los basados son de las abiertas; cómo acabó, de las cerradas; con todas, todo", () => {
    const solo = (plazo: "abiertas" | "cerradas") => COLUMNAS.filter((c) => !aplica(c, plazo));
    expect(solo("cerradas")).toEqual(["baja", "basados", "basados_organo", "esperadas", "score"]);
    expect(solo("abiertas")).toEqual(["adjudicatario", "adjudicado", "baja_real", "ofertas", "pyme", "adjudicacion"]);
    expect(COLUMNAS.every((c) => aplica(c, "todas"))).toBe(true);
  });

  it("con las cerradas, las fechas se reparten por trimestres iguales hasta hoy", () => {
    const { cortes, ejes, resto } = escalaDe("cierre", HOY, [], String, "cerradas");
    expect(resto).toBe(false);
    expect(cortes.slice(1, 4).map((dia) => diaDeNumero(dia))).toEqual(["2021-01-01", "2021-04-01", "2021-07-01"]);
    expect(diaDeNumero(cortes.at(-2)!)).toBe("2026-10-01");
    expect(ejes.map(({ rotulo: eje }) => eje)).toEqual(["2021", "2024", "hoy"]);
    // Con todas, lo que queda por cerrar va detrás de hoy.
    expect(escalaDe("cierre", HOY, [], String, "todas").cortes.slice(-3)).toEqual([HOY, HOY + 15, Infinity]);
  });

  it("el primer día de un trimestre, hoy no abre dos tramos", () => {
    const primero = diaNumero("2027-01-01")!;
    const { cortes, xs, ejes } = escalaDe("cierre", primero, [], String, "todas");
    expect(new Set(cortes).size).toBe(cortes.length);
    expect(ejes.at(-1)).toEqual({ x: xs[cortes.indexOf(primero)], rotulo: "hoy" });
  });
});

describe("dicha en el titular", () => {
  const dice = (consulta: string) =>
    trozos(filtrosDe(consulta), rotulo, HOY)
      .map(({ union, texto }) => `${union} ${texto}`.trim())
      .join(" ")
      .replace(/\s/g, " ");

  it.each([
    ["estimada=SAP", "que parecen de SAP"],
    ["cpv=722", "del CPV 722 Servicios de programación"],
    ["con_iva_min=121000", "con importe con IVA de 121 mil € o más"],
    ["valor_max=999999.99", "con valor estimado de menos de 1 M €"],
    // La celda da un intervalo: el filtro dice que mira su centro.
    ["baja_min=7.5", "con baja estimada central de 7,5% o más"],
    // Un filtro no se redondea: «5,3%» sería otro.
    ["baja_min=5.25", "con baja estimada central de 5,25% o más"],
    [
      "ministerio=Ministerio de Hacienda|Ministerio del Interior",
      "del Ministerio de Hacienda o Ministerio del Interior",
    ],
    ["ministerio=Ministerio para la Transición Ecológica", "del Ministerio para la Transición Ecológica"],
    ["sin_sector=sanidad", "fuera del sector Sanidad"],
    ["tramitacion=2", "con tramitación urgente"],
    ["sistema=sda,marco", "que son sistema dinámico de adquisición o acuerdo marco"],
    ["sistema=ninguno", "sin acuerdo marco ni sistema dinámico"],
    // Quitar «ninguno» deja también las que no lo dicen.
    ["sin_sistema=ninguno", "con acuerdo marco o sistema dinámico, o sin dato de acuerdo marco"],
    ["sin_sistema=ninguno,-", "con acuerdo marco o sistema dinámico"],
    ["sin_sistema=marco", "sin contar las que son acuerdo marco"],
    // Con otro valor elegido, las que no lo dicen ya no están.
    ["certificaciones=ENS&sin_certificaciones=ninguna", "que piden ENS con certificaciones de empresa"],
    ["sin_garantia=5", "sin contar las de garantía definitiva del 5%"],
    ["sin_tramitacion=2", "sin contar las de tramitación urgente"],
    ["importe_max=1500.75", "de hasta 1500,75 €"],
    ["basados_min=100000", "con contratos basados de 100 mil € o más"],
    ["basados_organo_min=1000000", "con basados del órgano de 1 M € o más"],
    ["lotes_max=0", "sin lotes"],
    ["lotes_min=1&lotes_max=1", "con 1 lote"],
    ["lotes_min=2", "con 2 lotes o más"],
    ["esperadas_max=1", "con hasta 1 oferta esperada"],
    ["esperadas_min=2&esperadas_max=4", "con entre 2 y 4 ofertas esperadas"],
    ["esperadas_max=2&sin_esperadas=1", "con hasta 2 ofertas esperadas, o sin estimación"],
    ["precio_min=100", "con peso del precio de 100%"],
    ["precio_max=49.99", "con peso del precio de menos de 50%"],
    ["garantia=5", "con garantía definitiva del 5%"],
    ["vacios=garantia", "sin garantía publicada"],
    ["certificaciones=ENS,ninguna", "que piden ENS o sin certificaciones de empresa"],
    ["vacios=certificaciones", "sin pliego leído"],
    ["sin_certificaciones=ENS,Otras", "sin contar las que piden ENS u otras certificaciones"],
    ["sin_certificaciones=ENS,ninguna", "sin contar las que piden ENS o «sin certificaciones de empresa»"],
    ["sin_certificaciones=ninguna", "con certificaciones de empresa, o sin pliego leído"],
    ["pliegos=leidos", "con los pliegos leídos"],
    ["pliegos=sin_publicar", "con los pliegos sin publicar"],
    ["cambio_desde=2026-12-24", "con cambios desde el 24 dic"],
    ["llegada_desde=2026-12-31", "llegadas a Outvey hoy"],
    ["duracion_min=6&duracion_max=12", "que duran entre 6 y 12 meses"],
    ["duracion_max=11.99", "que duran menos de 12 meses"],
    ["duracion_min=9&duracion_max=11.99", "que duran entre 9 y menos de 12 meses"],
    ["duracion_min=24&sin_duracion=1", "que duran 24 meses o más, o sin dato"],
    ["importe_min=1000000&sin_importe=1", "de 1 M € o más, o sin importe"],
    ["duracion_max=1", "que duran hasta 1 mes"],
    ["inicio_desde=2027-01-01&inicio_hasta=2027-03-31", "que empiezan del 1 ene al 31 mar"],
    ["fin_hasta=2027-12-31", "que terminan hasta el 31 dic 2027"],
    ["prorroga=si", "de contrato prorrogable"],
    ["sin_prorroga=si", "sin contar las de contrato prorrogable"],
    ["fondos=si", "con fondos europeos"],
    ["fondos=si,-", "con fondos europeos o sin dato de fondos europeos"],
    ["sin_fondos=si", "sin fondos europeos, o sin dato de fondos europeos"],
    ["sin_fondos=si,-", "sin fondos europeos"],
    ["adjudicatario=Uno, S.L.|Dos, S.A.", "adjudicadas a Uno, S.L. o Dos, S.A."],
    ["sin_adjudicatario=-", "con adjudicatario"],
    ["adjudicado_min=100000", "adjudicadas por 100 mil € o más"],
    ["baja_real_min=20", "con baja real de 20% o más"],
    ["ofertas_min=1&ofertas_max=1", "con 1 oferta"],
    ["ofertas_max=3", "con hasta 3 ofertas"],
    ["pyme=si", "que ganó una empresa pyme"],
    ["sin_pyme=si", "sin contar las que ganó una empresa pyme"],
    ["adjudicacion_desde=2026-12-01", "adjudicadas desde el 1 dic"],
    // El enlace con la anterior se deduce: no se afirma, tampoco al quitar.
    ["anterior=desierto,anulada", "que parecen repetir una convocatoria desierta o anulada"],
    ["sin_anterior=desistimiento", "sin contar las que parecen repetir una convocatoria dejada por desistimiento"],
    ["sin_anterior=-", "que parecen repetir una convocatoria fallida"],
    ["anterior=-", "sin convocatoria anterior fallida"],
  ])("«%s» → «%s»", (consulta, frase) => {
    expect(dice(consulta)).toBe(frase);
  });

  it("entre las cerradas se habla en pasado, y antes de hoy sí hay cierres", () => {
    const cierre = (consulta: string, plazo: "cerradas" | "todas") =>
      trozos(filtrosDe(consulta), rotulo, HOY, undefined, plazo).map(({ union, texto }) => `${union} ${texto}`);
    expect(cierre("cierre_desde=2025-01-01&cierre_hasta=2025-12-31", "cerradas")).toEqual([
      "con cierre del 1 ene 2025 al 31 dic 2025",
    ]);
    expect(cierre("cierre_hasta=2026-12-31", "todas")).toEqual(["con cierre hasta el 31 dic"]);
  });

  it("con una sola, la frase va en singular", () => {
    const uniones = [...DIMENSIONES.flatMap((d) => DIMENSION[d].union), ...MAGNITUDES.map((m) => MAGNITUD[m].union)];
    expect([...new Set(uniones.filter((union) => enSingular(union) !== union).map(enSingular))].sort()).toEqual([
      "adjudicada",
      "adjudicada a",
      "adjudicada por",
      "llegada a Outvey",
      "publicada",
      "que cierra",
      "que dura",
      "que empieza",
      "que es",
      "que no esté en",
      "que no parece de",
      "que no sea de",
      "que no sea del",
      "que no sea del portal",
      "que no tenga los pliegos",
      "que no vaya por",
      "que parece de",
      "que parece repetir una convocatoria",
      "que pide",
      "que termina",
    ]);
    expect(enSingular("que hablan de")).toBe("que habla de");
  });

  it("suelta, se entiende sin la frase", () => {
    const sueltos = trozos(filtrosDe("garantia=5&duracion_min=12&lotes_min=2&pliegos=leidos&ccaa=Aragón"), rotulo, HOY);
    expect(sueltos.map(enCorto)).toEqual([
      "Aragón",
      "2 lotes o más",
      "con garantía definitiva del 5%",
      "con los pliegos leídos",
      "Duración 12 meses o más",
    ]);
  });
});
