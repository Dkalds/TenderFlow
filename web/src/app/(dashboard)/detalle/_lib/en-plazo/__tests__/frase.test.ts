import { describe, expect, it } from "vitest";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { conTramo, conValor, diaDeNumero, MAGNITUDES, SIN_DATO, SIN_FILTROS, type Filtros } from "../filtros";
import { EJEMPLOS } from "../ejemplos";
import { estadoDeConsulta } from "../estado";
import { leerFrase, sumarLectura } from "../frase";
import { completar, terminosDe } from "../terminos";
import { enCorto, quitarEnPalabras, tramoEnPalabras, trozos, trozosQueCaben } from "../titular";
import { HOY, rotulo } from "./fixtures";

const uno = (valor: string, nombre = valor) => ({ valor, nombre });
const TERMINOS = [
  ...terminosDe("tecnologia", [
    uno("SAP"),
    uno("ORACLE", "Oracle"),
    uno("MICROSOFT", "Microsoft Dynamics / Azure"),
    uno("DATOS_IA", "Datos e IA"),
    uno("CIBERSEGURIDAD", "Ciberseguridad"),
    uno("RRHH_NOMINA", "RRHH y nómina"),
  ]),
  ...terminosDe("ccaa", [uno("Cataluña"), uno("Comunidad de Madrid"), uno("Aragón")]),
  ...terminosDe("organo", [uno("Ayuntamiento de Madrid")]),
  ...terminosDe("tipo", [uno("2", "Servicios")]),
];
const lee = (frase: string) => leerFrase(frase, TERMINOS, HOY);
const enPalabras = (filtros: Filtros) =>
  trozos(filtros, rotulo, HOY)
    .map((t) => `${t.union} ${t.texto}`.trim())
    .join(" ")
    // `Intl` separa la cifra del símbolo con un espacio duro.
    .replace(/\u00a0/g, " ");
const dicho = (frase: string) => enPalabras(lee(frase).filtros);
const cierre = (frase: string) => lee(frase).filtros.tramos.cierre.map((d) => d && diaDeNumero(d));

describe("leer una frase", () => {
  it("la entera: tecnología, importe, comunidad fuera y plazo", () => {
    expect(dicho("SAP o Oracle de más de 100 mil, sin Madrid, que cierren antes del 20 de enero")).toBe(
      "de SAP u Oracle de 100 mil € o más fuera de Comunidad de Madrid que cierran hasta el 19 ene",
    );
  });

  it("lo que se niega alcanza a toda la lista, y no a lo que viene después", () => {
    const { tecnologia, ccaa } = lee("sin SAP, Oracle ni Microsoft en Cataluña").filtros.cortes;
    expect(tecnologia).toEqual({ si: [], no: ["SAP", "ORACLE", "MICROSOFT"] });
    expect(ccaa).toEqual({ si: ["Cataluña"], no: [] });
    expect(lee("SAP pero no Oracle").filtros.cortes.tecnologia).toEqual({ si: ["SAP"], no: ["ORACLE"] });
    expect(lee("SAP pero no Oracle").filtros.q).toBe("");
  });

  it.each([
    "que no sea de SAP",
    "que no sean SAP",
    "no quiero SAP",
    "no quiero ver SAP",
    "que no incluya SAP",
    "no me interesa SAP",
    "nada de SAP",
  ])("«%s» lo deja fuera, y no busca esas palabras", (frase) => {
    const { cortes, q } = lee(frase).filtros;
    expect(cortes.tecnologia).toEqual({ si: [], no: ["SAP"] });
    expect(q).toBe("");
  });

  it.each([
    ...[
      "que no sean",
      "que no son",
      "que no estén",
      "que no están",
      "que no han sido",
      "que no hayan sido",
      "no fueron",
    ],
    ...[
      "fuera las",
      "menos las",
      "salvo las",
      "excepto las",
      "exceptuando las",
      "quitando las",
      "quitar las",
      "ni las",
    ],
    ...["tampoco las", "excluye las", "excluyendo las", "sin incluir las", "sin contar las", "que no incluya las"],
    ...["no quiero ver nada de las", "no me interesan las"],
    ...["excluyendo las licitaciones", "tampoco quiero contratos", "no busco concursos", "sin contar con las"],
  ])("«%s» niega igual un nombre, una fecha, un importe, las calientes y el plazo", (no) => {
    const { cortes, tramos } = lee(`${no} de SAP`).filtros;
    expect([cortes.tecnologia, tramos]).toEqual([{ si: [], no: ["SAP"] }, SIN_FILTROS.tramos]);
    expect(lee(`${no} publicadas este mes`).filtros.tramos.publicacion).toEqual([null, HOY - 31]);
    expect(lee(`${no} de más de 100 mil euros`).filtros.tramos.importe).toEqual([null, 100_000]);
    expect(lee(`${no} calientes`).filtros.tramos.score).toEqual([null, 74]);
    expect(leerFrase(`${no} cerradas`, TERMINOS, HOY, "todas").plazo).toBe("abiertas");
    expect(lee(`${no} adjudicadas`).filtros.cortes.adjudicatario).toEqual({ si: [SIN_DATO], no: [] });
    for (const que of ["de SAP", "publicadas este mes", "de más de 100 mil euros", "calientes", "adjudicadas"]) {
      expect(lee(`${no} ${que}`).filtros.q).toBe("");
    }
  });

  it("«que no esté en Madrid» deja fuera Madrid", () => {
    expect(lee("SAP que no esté en Madrid").filtros).toMatchObject({
      q: "",
      cortes: { tecnologia: { si: ["SAP"], no: [] }, ccaa: { si: [], no: ["Comunidad de Madrid"] } },
    });
  });

  it.each(["no quiero ni SAP ni Oracle", "que no sean ni de SAP ni de Oracle", "no quiero SAP ni tampoco Oracle"])(
    "«%s» deja fuera las dos, y no busca el «no»",
    (frase) => {
      const { cortes, q } = lee(frase).filtros;
      expect([cortes.tecnologia, q]).toEqual([{ si: [], no: ["SAP", "ORACLE"] }, ""]);
    },
  );

  it("«que no hayan sido publicadas por» un órgano lo deja fuera", () => {
    const { cortes, q } = lee("que no hayan sido publicadas por el Ayuntamiento de Madrid").filtros;
    expect([cortes.organo, q]).toEqual([{ si: [], no: ["Ayuntamiento de Madrid"] }, ""]);
  });

  it.each([
    ["SAP excluyendo mantenimiento", "excluyendo mantenimiento"],
    ["SAP sin migración a la nube en Aragón", "sin migración a la nube"],
    ["SAP sin mantenimiento, sin obras", "sin mantenimiento, sin obras"],
    ["SAP fuera de plazo", "fuera de plazo"],
    ["SAP que no están en plazo", "no están en plazo"],
    ["SAP que no sean abiertos", "no sean abiertos"],
    ["SAP que no duren 2 años", "no duren 2 años"],
    // Ni lo que lleva detrás, aunque a solas sea un filtro, ni el resto de la lista.
    ["SAP sin licencias de Microsoft", "sin licencias de Microsoft"],
    ["SAP que no incluyan licencias de Oracle o Microsoft", "no incluyan licencias de Oracle o Microsoft"],
    ["SAP sin experiencia en Oracle y soporte", "sin experiencia en Oracle y soporte"],
    ["SAP que no paguen más de 100 mil euros", "no paguen más de 100 mil euros"],
    ["SAP sin separación en lotes", "sin separación en lotes"],
    ["SAP sin mantenimiento, soporte ni formación", "sin mantenimiento, soporte ni formación"],
    ["SAP sin mantenimiento, soporte y formación", "sin mantenimiento, soporte y formación"],
    ['SAP sin "alta disponibilidad"', 'sin "alta disponibilidad"'],
    // A medio escribir, o sin negar nada, no hay nada que no se entienda.
    ["SAP sin", ""],
    ["SAP nada más", ""],
    ["nada más que SAP", ""],
  ])(
    "«%s»: lo que se niega y no es un filtro se dice, y no se busca, que traería lo contrario",
    (frase, noEntiendo) => {
      const leida = lee(frase);
      expect(leida.noEntiendo).toBe(noEntiendo);
      expect(leida.filtros).toMatchObject({ q: "", cortes: { tecnologia: { si: ["SAP"], no: [] } } });
    },
  );

  it("nada de lo que se niega da lo mismo que sin negar, ni se busca, ni se cuela un trozo", () => {
    const QUE = [
      ...["SAP", "Madrid", "servicios", "más de 100 mil euros", "calientes", "15 días", "el viernes", "este trimestre"],
      ...["lotes", "3 lotes", "más de 3 lotes", "lote único", "2 años", "más de 2 años", "una sola oferta", "ofertas"],
      ...["competencia", "baja de más del 20%", "prórroga", "acuerdo marco", "importe", "adjudicatario", "adjudicadas"],
      ...["mantenimiento", "soporte 24 horas", "finales de mes", "2027", "3 técnicos", "S/4HANA", "100.000"],
    ];
    const DIRECTOS = ["sin", "que no sean de", "menos las de", "excepto", "nada de", "fuera de", "que no tengan"];
    // Con una palabra que no se conoce entre medias, y al final de una lista.
    const LEJOS = [
      "que no exijan",
      "sin ninguna exigencia de",
      "sin SAP ni",
      "sin SAP, prórroga ni",
      "sin mantenimiento o",
    ];
    // «Sin mantenimiento de más de 100 mil» y «sin mantenimiento en Madrid» no niegan el importe ni Madrid.
    const SUYOS = /^(?:Madrid|más de|baja|2 años|15 días|el viernes|este trimestre|finales|adjudicadas|calientes)/;
    for (const plazo of ["abiertas", "cerradas", "todas"] as const) {
      for (const no of [...DIRECTOS, ...LEJOS]) {
        for (const que of QUE) {
          if (LEJOS.includes(no) && SUYOS.test(que)) continue;
          const [si, negada] = [que, `${no} ${que}`].map((frase) => leerFrase(frase, TERMINOS, HOY, plazo));
          const dice = `«${no} ${que}»`;
          expect(negada.filtros.q, `${dice} se busca`).toBe("");
          expect(negada, `${dice} es «${que}»`).not.toEqual(si);
          for (const [d, { si: pide }] of Object.entries(si.filtros.cortes)) {
            const suyos = negada.filtros.cortes[d as keyof Filtros["cortes"]].si;
            expect(
              suyos.filter((v) => pide.includes(v)),
              dice,
            ).toEqual([]);
          }
          for (const m of MAGNITUDES) {
            const [[a, b], [c, d]] = [si.filtros.tramos[m], negada.filtros.tramos[m]];
            if ((a ?? b) == null || (c ?? d) == null) continue;
            const comun = Math.min(b ?? Infinity, d ?? Infinity) - Math.max(a ?? -Infinity, c ?? -Infinity);
            expect(comun, `${dice} repite ${m}`).toBeLessThanOrEqual(0);
          }
        }
      }
    }
  });

  it("el «no» es de toda la lista, aunque cada cosa sea de una columna", () => {
    const leida = (frase: string) => {
      const { cortes, tramos, q } = lee(frase).filtros;
      return [cortes.sistema, cortes.prorroga.si, tramos.lotes, q];
    };
    const [MARCO, NADA] = [
      { si: [], no: ["marco"] },
      { si: [], no: [] },
    ];
    expect(leida("sin lotes y/o prórroga")).toEqual([NADA, ["no"], [null, 0], ""]);
    expect(leida("sin lotes, prórroga ni acuerdo marco")).toEqual([MARCO, ["no"], [null, 0], ""]);
    expect(leida("sin lotes, prórroga y acuerdo marco")).toEqual([MARCO, ["no"], [null, 0], ""]);
    expect(leida("sin lotes, prórroga sí")).toEqual([NADA, ["si"], [null, 0], ""]);
    expect(lee("excepto acuerdos marco y sistemas dinámicos").filtros.cortes.sistema.no).toEqual(["marco", "sda"]);
    // Lo que empieza de otra manera ya es otra cosa.
    expect(leida("sin lotes y con prórroga")).toEqual([NADA, ["si"], [null, 0], ""]);
    expect(lee("sin lotes y más de 100 mil euros").filtros.tramos.importe).toEqual([100_000, null]);
    expect(lee("sin SAP de Madrid y Aragón").filtros.cortes.ccaa.si).toEqual(["Comunidad de Madrid", "Aragón"]);
    // Y un nombre con «y» no es una lista.
    expect(lee("sin RRHH y nómina").filtros.cortes.tecnologia.no).toEqual(["RRHH_NOMINA"]);
  });

  it.each([
    ["sin Oracle o soporte", "ni soporte"],
    ["sin Oracle y mantenimiento", "ni mantenimiento"],
  ])("«%s»: lo que no se entiende de la lista se queda negado para corregirlo", (frase, noEntiendo) => {
    const leida = lee(frase);
    expect(leida).toMatchObject({ noEntiendo, filtros: { q: "", cortes: { tecnologia: { si: [], no: ["ORACLE"] } } } });
    expect(lee(noEntiendo)).toMatchObject({ noEntiendo, filtros: { q: "" } });
  });

  it.each([
    ["sin SAP y superior a 100 mil", "sin SAP de 100 mil € o más"],
    ["sin lotes y máximo 100 mil euros", "de hasta 100 mil € sin lotes"],
    ["que no sea de Madrid y supere los 100 mil", "de 100 mil € o más fuera de Comunidad de Madrid"],
    ["que no sea de Madrid y sea de SAP", "de SAP fuera de Comunidad de Madrid"],
    ["no quiero Madrid y quiero SAP", "de SAP fuera de Comunidad de Madrid"],
    ["sin SAP y poca competencia", "sin SAP con hasta 2 ofertas esperadas"],
  ])("lo que se pide después de la «y» no se niega: «%s»", (frase, esperado) => {
    expect(dicho(frase)).toBe(esperado);
    expect(lee(frase)).toMatchObject({ noEntiendo: "", filtros: { q: "" } });
  });

  it.each(["sin Madrid y SAP", "sin lotes y SAP", "no en Madrid y Oracle"])(
    "una lista de cosas distintas puede ser las dos cosas, y no se adivina: «%s»",
    (frase) => expect(lee(frase)).toMatchObject({ filtros: SIN_FILTROS, noEntiendo: frase }),
  );

  it.each(["no solo en Madrid", "no solamente Madrid", "no solo abiertas", "no solo SAP sino también Oracle"])(
    "«%s» no es «solo», ni lo contrario",
    (frase) => expect(lee(frase)).toEqual({ filtros: SIN_FILTROS, solo: false, plazo: null, noEntiendo: frase }),
  );

  it.each([
    "sin servicios de limpieza",
    "que no sean servicios de limpieza",
    "sin SAP Business One",
    "sin datos personales",
    "sin lotes reservados",
    "sin prórroga forzosa",
    "sin acuerdo marco de homologación",
  ])("negar algo con apellido no niega el resto: «%s»", (frase) => {
    expect(lee(frase)).toMatchObject({ filtros: SIN_FILTROS, noEntiendo: frase.replace(/^que /, "") });
  });

  it("lo que lleva detrás y es otra cosa no es su apellido", () => {
    expect(lee("sin SAP en Madrid de más de 100 mil euros")).toMatchObject({
      noEntiendo: "",
      filtros: {
        q: "",
        cortes: { tecnologia: { si: [], no: ["SAP"] }, ccaa: { si: ["Comunidad de Madrid"], no: [] } },
        tramos: { importe: [100_000, null] },
      },
    });
    expect(lee("fuera de Madrid mantenimiento").filtros.q).toBe("mantenimiento");
  });

  describe("a cuál de los nombres le toca el «no»", () => {
    const CON_MAS = [
      ...TERMINOS,
      ...terminosDe("provincia", [uno("Barcelona"), uno("Sevilla")]),
      ...terminosDe("tipo", [uno("3", "Obras")]),
    ];
    /** Lo que pide, lo que deja fuera y lo que no entiende. */
    const reparto = (frase: string) => {
      const { filtros, noEntiendo } = leerFrase(frase, CON_MAS, HOY);
      const cortes = Object.values(filtros.cortes);
      return [cortes.flatMap(({ si }) => si).sort(), cortes.flatMap(({ no }) => no).sort(), noEntiendo, filtros.q];
    };
    const MADRID = "Comunidad de Madrid";

    it.each([
      ["SAP, Oracle no", ["SAP"], ["ORACLE"]],
      ["Madrid no, Cataluña sí", ["Cataluña"], [MADRID]],
      ["Madrid no y Cataluña sí", ["Cataluña"], [MADRID]],
      ["Madrid no pero Cataluña sí", ["Cataluña"], [MADRID]],
      ["obras no y servicios sí", ["2"], ["3"]],
      ["SAP (Oracle no)", ["SAP"], ["ORACLE"]],
      ["SAP tampoco (Oracle sí)", ["ORACLE"], ["SAP"]],
      ["Madrid no la quiero ver", [], [MADRID]],
      // Lo que no se ha leído arrastra al nombre del que cuelga.
      ["servicios de limpieza no", [], [], "servicios de limpieza no"],
      ["SAP y mantenimiento no", [], [], "SAP y mantenimiento no"],
      ["Madrid no, Barcelona tampoco", [], ["Barcelona", MADRID]],
      ["SAP en Madrid, obras no.", [MADRID, "SAP"], ["3"]],
      ["Madrid nunca", [], [MADRID]],
      ["de Madrid, ninguna", [], [MADRID]],
      ["obras aparte", [], ["3"]],
      ["obras excluidas", [], ["3"]],
      ["Madrid no me interesa", [], [MADRID]],
      ["SAP, las obras no me interesan", ["SAP"], ["3"]],
      ["Oracle no lo quiero", [], ["ORACLE"]],
      ["acuerdos marco no", [], [], "acuerdos marco no"],
      ["más de 3 lotes no", [], [], "más de 3 lotes no"],
      ["SAP, mantenimiento no", ["SAP"], [], "mantenimiento no"],
      // Puede ser «SAP, y Oracle no», o ninguna de las dos.
      ["SAP y Oracle no", [], [], "SAP y Oracle no"],
      ["SAP, Oracle y Microsoft no", [], [], "SAP, Oracle y Microsoft no"],
      ["SAP sí y Oracle no", ["SAP"], ["ORACLE"]],
    ])("detrás: «%s»", (frase, si, no, noEntiendo = "") => {
      expect(reparto(frase)).toEqual([si, no, noEntiendo, ""]);
    });

    it.each([
      ["SAP no Oracle", ["SAP"], ["ORACLE"]],
      ["servicios no obras", ["2"], ["3"]],
      ["en Cataluña no Barcelona", ["Cataluña"], ["Barcelona"]],
      ["no quiero obras y sí servicios", ["2"], ["3"]],
      ["distinto a SAP", [], ["SAP"]],
      ["excluidas las obras", [], ["3"]],
    ])("entre medias o delante: «%s»", (frase, si, no) => {
      expect(reparto(frase)).toEqual([si, no, "", ""]);
    });

    it.each([
      ["excepto Barcelona, en Cataluña", ["Cataluña"], ["Barcelona"]],
      ["fuera de Madrid, en Cataluña", ["Cataluña"], [MADRID]],
      ["fuera de Madrid de más de 100 mil en Sevilla", ["Sevilla"], [MADRID]],
      ["sin Oracle, con prórroga, SAP", ["SAP", "si"], ["ORACLE"]],
      ["fuera de Madrid y Sevilla", [], [MADRID, "Sevilla"]],
      ["fuera de Madrid, Barcelona y Sevilla", [], ["Barcelona", MADRID, "Sevilla"]],
      ["SAP sin Oracle y Microsoft", ["SAP"], ["MICROSOFT", "ORACLE"]],
      ["Cataluña sin Barcelona, Sevilla ni Madrid", ["Cataluña"], ["Barcelona", MADRID, "Sevilla"]],
      // Lo de detrás puede ir con lo que se niega o con lo que se pide.
      ["SAP sin Barcelona, Cataluña", ["SAP"], [], "sin Barcelona, Cataluña"],
      ["Cataluña menos Barcelona, Aragón", ["Cataluña"], [], "menos Barcelona, Aragón"],
      ["Cataluña, excepto Barcelona, y Aragón", ["Cataluña"], [], "excepto Barcelona, y Aragón"],
      ["SAP, no Oracle, Microsoft", ["SAP"], [], "no Oracle, Microsoft"],
      ["no en Madrid, en Cataluña", [], [], "no en Madrid, en Cataluña"],
      // La lista va entera: el último no se pide por quedarse sin su «no».
      ["SAP sin Oracle, Microsoft y Datos e IA", ["SAP"], [], "sin Oracle, Microsoft y Datos e IA"],
      ["fuera de Madrid, Barcelona, Sevilla", [], [], "fuera de Madrid, Barcelona, Sevilla"],
      ["no quiero obras en Madrid ni en Cataluña", [], ["3"], "Madrid ni en Cataluña"],
      ["Cataluña (sin Barcelona) y Madrid", ["Cataluña", MADRID], ["Barcelona"]],
      ["-Oracle SAP", ["SAP"], ["ORACLE"]],
      ["sin obras, servicios y SAP", [], ["3"], "ni servicios y SAP"],
      ["sin obras, servicios ni SAP", [], ["2", "3", "SAP"]],
      ["sin Madrid, SAP y Oracle", ["ORACLE", "SAP"], [MADRID]],
      ["SAP ni en Madrid, ni en Cataluña, en Aragón", ["SAP"], [MADRID], "ni en Cataluña, en Aragón"],
    ])("hasta dónde llega: «%s»", (frase, si, no, noEntiendo = "") => {
      expect(reparto(frase)).toEqual([si, no, noEntiendo, ""]);
    });

    it.each([
      ["no obras, servicios sí", ["2"], ["3"]],
      ["SAP, no Oracle pero Microsoft sí", ["MICROSOFT", "SAP"], ["ORACLE"]],
      ["en Madrid no quiero obras pero servicios sí", ["2", MADRID], ["3"]],
      ["en Madrid, no obras y servicios sí", ["2", MADRID], ["3"]],
      // El «no» puede ser del de delante o del de detrás.
      ["Madrid no Cataluña sí", [], [], "Madrid no Cataluña sí"],
      ["Madrid no Cataluña no", [], [], "Madrid no Cataluña no"],
      ["servicios no en Madrid sí", [], [], "servicios no en Madrid sí"],
      ["no obras, servicios y SAP sí", ["SAP"], [], "no obras, servicios"],
      ["no en Barcelona, Madrid y Cataluña sí", [], [], "no en Barcelona, Madrid y Cataluña sí"],
    ])("lo que lleva detrás un «sí» se pide: «%s»", (frase, si, no, noEntiendo = "") => {
      expect(reparto(frase)).toEqual([si, no, noEntiendo, ""]);
    });

    it.each([
      ["SAP que no se ejecute en Madrid", "no se ejecute en Madrid"],
      ["SAP, no me muestres Madrid", "no me muestres Madrid"],
      ["SAP, en ningún caso Madrid", "ningún caso Madrid"],
      ["SAP no convocadas por el Ayuntamiento de Madrid", "no convocadas por el Ayuntamiento de Madrid"],
    ])("con algo en medio que no se entiende no se pide lo que se niega: «%s»", (frase, noEntiendo) => {
      expect(reparto(frase)).toEqual([["SAP"], [], noEntiendo, ""]);
    });

    it("el de un plazo o una fecha", () => {
      expect(leerFrase("cerradas no", TERMINOS, HOY, "todas").plazo).toBe("abiertas");
      expect(lee("esta semana no").filtros.tramos.cierre).toEqual(
        lee("que no cierren esta semana").filtros.tramos.cierre,
      );
      expect(lee("que cierren el viernes no")).toMatchObject({
        filtros: SIN_FILTROS,
        noEntiendo: "que cierren el viernes no",
      });
    });
  });

  it.each([
    ...["a excepción de SAP", "con excepción de SAP", "distintas de SAP", "aparte de SAP", "descartar SAP"],
    ...["evitar SAP", "nunca SAP", "ninguna de SAP", "-SAP"],
  ])("«%s» también lo deja fuera", (frase) => {
    const { cortes, q } = lee(frase).filtros;
    expect([cortes.tecnologia, q]).toEqual([{ si: [], no: ["SAP"] }, ""]);
  });

  it.each(["sin SAP & Oracle", "sin SAP + Oracle"])("«%s» deja fuera las dos", (frase) => {
    expect(lee(frase).filtros.cortes.tecnologia).toEqual({ si: [], no: ["SAP", "ORACLE"] });
  });

  it.each(['sin "SAP" y "Oracle"', 'sin "SAP", "Oracle"'])("el «no» es de todas las comillas: %s", (frase) => {
    expect(lee(frase)).toMatchObject({ filtros: SIN_FILTROS, noEntiendo: frase });
  });

  it("las pulgadas no son comillas", () => {
    expect(lee('monitores de 27" y 32" en Madrid').filtros).toMatchObject({
      q: 'monitores 27" 32"',
      cortes: { ccaa: { si: ["Comunidad de Madrid"] } },
    });
  });

  it.each([
    ['"personas sin hogar"', '"personas sin hogar"', []],
    ["SAP «mantenimiento de 2 años» urgente", '"mantenimiento de 2 años" urgente', ["SAP"]],
    ["“no docente” SAP", '"no docente"', ["SAP"]],
  ])("lo que va entre comillas se busca tal cual: %s", (frase, q, tecnologia) => {
    const { filtros, noEntiendo } = lee(frase);
    expect([filtros.q, filtros.cortes.tecnologia.si, filtros.tramos, noEntiendo]).toEqual([
      q,
      tecnologia,
      SIN_FILTROS.tramos,
      "",
    ]);
  });

  it.each([
    ["sin lotes", "sin lotes"],
    ["no divididos en lotes", "sin lotes"],
    ["sin división en lotes", "sin lotes"],
    ["que no se divida en lotes", "sin lotes"],
    ["con lotes", "con 1 lote o más"],
    ["varios lotes", "con 2 lotes o más"],
    ["que no superen los 3 lotes", "con hasta 3 lotes"],
    ["un solo lote", "con hasta 1 lote"],
    ["que no superen los 2 años", "que duran hasta 24 meses"],
    ["que no excedan de 2 años", "que duran hasta 24 meses"],
    ["sin pasar de 2 años", "que duran hasta 24 meses"],
    ["sin pasar de 3 lotes", "con hasta 3 lotes"],
    ["duración mínima de 2 años", "que duran 24 meses o más"],
    ["que no superen el 20% de baja", "con baja estimada central de hasta 20%"],
    ["que no superen los 100 mil euros", "de hasta 100 mil €"],
    ["que superen los 100 mil euros", "de 100 mil € o más"],
    ["lote único", "con hasta 1 lote"],
    ["más de 3 lotes", "con 4 lotes o más"],
    ["no más de 3 lotes", "con hasta 3 lotes"],
    ["menos de dos lotes", "con hasta 1 lote"],
    ["entre 2 y 5 lotes", "con entre 2 y 5 lotes"],
    ["más de 3 lotes y menos de 10 lotes", "con entre 4 y 9 lotes"],
    ["contratos de más de 2 años", "que duran más de 24 meses"],
    ["que no duren más de 2 años", "que duran hasta 24 meses"],
    ["de 12 a 24 meses", "que duran entre 12 y 24 meses"],
    ["una sola oferta", "con hasta 1 oferta esperada"],
    ["único licitador", "con hasta 1 oferta esperada"],
    ["baja esperada de más del 15%", "con baja estimada central de 15% o más"],
    ["con baja estimada central de 15% o más", "con baja estimada central de 15% o más"],
    ["sin importe", "sin dato de importe"],
    ["sin presupuesto", "sin dato de importe"],
    ["más de 100.000 € sin IVA", "de 100 mil € o más"],
    ["sin tecnología", "sin tecnología identificada"],
  ])("las columnas por su nombre: «%s»", (frase, esperado) => {
    expect(dicho(frase)).toBe(esperado);
    expect(lee(frase)).toMatchObject({ noEntiendo: "", filtros: { q: "" } });
  });

  it.each(["2 años con prórroga de 1 año", "2 años prorrogables por otro año", "2 años más 1 año de prórroga"])(
    "lo que dura la prórroga no es lo que dura el contrato: «%s»",
    (frase) => {
      const { cortes, tramos, q } = lee(frase).filtros;
      expect([tramos.duracion, cortes.prorroga.si, q]).toEqual([[24, 24], ["si"], ""]);
    },
  );

  it("las columnas de opciones y las de las cerradas", () => {
    const cortes = (frase: string) => leerFrase(frase, TERMINOS, HOY, "cerradas").filtros.cortes;
    expect(cortes("SAP con prórroga").prorroga).toEqual({ si: ["si"], no: [] });
    for (const sin of ["sin", "sin ninguna", "sin posibilidad de", "que no permitan", "que no prevean"]) {
      expect(cortes(`SAP ${sin} prórroga`).prorroga, sin).toEqual({ si: ["no"], no: [] });
    }
    expect(cortes("acuerdo marco").sistema).toEqual({ si: ["marco"], no: [] });
    expect(cortes("sin acuerdo marco").sistema).toEqual({ si: [], no: ["marco"] });
    expect(cortes("basados en un acuerdo marco").sistema.si).toEqual(["basado_marco"]);
    expect(cortes("sin adjudicatario").adjudicatario.si).toEqual([SIN_DATO]);
    const { tramos } = leerFrase("una sola oferta, baja de más del 20%", TERMINOS, HOY, "cerradas").filtros;
    expect([tramos.ofertas, tramos.baja_real]).toEqual([
      [1, 1],
      [20, null],
    ]);
  });

  it("«sin importe» quita el tramo que hubiera, y un tramo quita el «sin importe»", () => {
    const conTope = lee("más de 100 mil").filtros;
    const sinDato = sumarLectura(conTope, lee("sin importe"));
    expect([sinDato.tramos.importe, sinDato.conSinDato]).toEqual([[null, null], ["importe"]]);
    const otraVez = sumarLectura(sinDato, lee("más de 100 mil"));
    expect([otraVez.tramos.importe, otraVez.conSinDato]).toEqual([[100_000, null], []]);
  });

  it.each([
    "personas mayores de 65 años",
    "escuelas infantiles de 0 a 3 años",
    "escuelas infantiles de 0-3 años",
    "garantía de 3 años",
    "3 años de garantía",
    "garantía mínima de 3 años",
    "garantía de al menos 3 años",
    "ampliación de garantía a 3 años",
    "experiencia de más de 5 años",
    "niños de 3 a 12 años",
    "personas de más de 65 años",
    "inspección cada 2 años",
    "suministro de un lote de mobiliario",
    "una oferta formativa",
    "sistema dinámico de riego",
    "una semana cultural",
    "centro de día",
    "limpieza en fines de semana",
    "plazo de entrega de dos semanas",
    "servicio de dos semanas",
    "plazo de ejecución de 15 días",
    "plazo de ejecución superior a 15 días",
    "soporte 24/7",
  ])("«%s» no es una columna ni un plazo", (frase) => {
    const { filtros, noEntiendo } = lee(frase);
    expect([filtros.tramos, filtros.cortes, noEntiendo]).toEqual([SIN_FILTROS.tramos, SIN_FILTROS.cortes, ""]);
  });

  it.each([
    ["provincia de Huesca", "provincia", { si: ["Huesca"], no: [] }],
    ["en la provincia de Huesca", "provincia", { si: ["Huesca"], no: [] }],
    ["fuera de la provincia de Huesca", "provincia", { si: [], no: ["Huesca"] }],
    ["en la comunidad autónoma de Aragón", "ccaa", { si: ["Aragón"], no: [] }],
    ["ciudad de Huesca", "provincia", { si: ["Huesca"], no: [] }],
    ["fuera de Madrid y Huesca", "provincia", { si: [], no: ["Huesca"] }],
  ] as const)("«%s» es el lugar, sin buscar la palabra", (frase, d, esperado) => {
    const { filtros } = leerFrase(frase, [...TERMINOS, ...terminosDe("provincia", [uno("Huesca")])], HOY);
    expect([filtros.cortes[d], filtros.q]).toEqual([esperado, ""]);
  });

  it("el nombre más largo gana: el Ayuntamiento de Madrid no es Madrid", () => {
    const { organo, ccaa } = lee("ayuntamiento de madrid").filtros.cortes;
    expect([organo.si, ccaa.si]).toEqual([["Ayuntamiento de Madrid"], []]);
  });

  it.each([
    ["entre 50 y 200 mil euros", "de entre 50 mil € y 200 mil €"],
    ["menos de 1,5 millones", "de hasta 1,5 M €"],
    ["desde 40.000 hasta 90.000", "de entre 40 mil € y 90 mil €"],
    ["con score de más de 70", "con Score de 70 o más"],
    ["las calientes", "con Score de 75 o más"],
    ["con poca competencia", "con hasta 2 ofertas esperadas"],
    ["sin poca competencia", "con 3 ofertas esperadas o más"],
    ["publicadas en los últimos 7 días", "publicadas desde el 24 dic"],
    ["servicios de nómina", "de Servicios de RRHH_NOMINA"],
    ["con un presupuesto de más de 100 mil euros", "de 100 mil € o más"],
    ["importe superior a 2 millones", "de 2 M € o más"],
    ["de 100 a 300 mil euros", "de entre 100 mil € y 300 mil €"],
    ["por debajo de 50 mil", "de hasta 50 mil €"],
    ["no más de 100 mil euros", "de hasta 100 mil €"],
    ["no menos de 100 mil euros", "de 100 mil € o más"],
    ["menos las de más de 100 mil euros", "de hasta 100 mil €"],
    ["menos las calientes", "con Score de hasta 74"],
  ])("«%s»", (frase, esperado) => expect(dicho(frase)).toBe(esperado));

  it("un año no es un importe, y un importe que parece un año sí lo es si dice su moneda", () => {
    expect(lee("SAP 2026 a 2027").filtros).toMatchObject({ q: "2026 2027", tramos: { importe: [null, null] } });
    expect(lee("desde 2027 Madrid").filtros.tramos.importe).toEqual([null, null]);
    expect(lee("más de 2000 €").filtros.tramos.importe).toEqual([2000, null]);
    expect(lee("entre 2000 y 5000 €").filtros.tramos.importe).toEqual([2000, 5000]);
    expect(lee("de 2000 € a 5000").filtros.tramos.importe).toEqual([2000, 5000]);
    expect(lee("entre 2026 y 2027").filtros.tramos.importe).toEqual([null, null]);
  });

  it.each(["expediente 1234-5678", "4400-12345", "1500 a 3000 usuarios"])(
    "dos números sin unidad ni moneda no son un importe: «%s»",
    (frase) => expect(lee(frase).filtros.tramos.importe).toEqual([null, null]),
  );

  it.each([
    ["cierran hoy", [null, "2026-12-31"]],
    ["mañana", ["2027-01-01", "2027-01-01"]],
    ["esta semana", [null, "2027-01-03"]],
    ["la semana que viene", ["2027-01-04", "2027-01-10"]],
    ["en 10 días", [null, "2027-01-10"]],
    ["cierran en más de 15 días", ["2027-01-16", null]],
    ["en menos de 15 días", [null, "2027-01-14"]],
    ["al menos 2 semanas", ["2027-01-14", null]],
    ["por lo menos 2 semanas", ["2027-01-14", null]],
    ["que no cierren hasta dentro de 10 días", ["2027-01-11", null]],
    ["plazo superior a 15 días", ["2027-01-16", null]],
    ["plazo superior a dos semanas", ["2027-01-15", null]],
    ["plazo inferior a 15 días", [null, "2027-01-14"]],
    ["en 10 días o más", ["2027-01-10", null]],
    ["en 10 días o menos", [null, "2027-01-10"]],
    ["a partir de 10 días", ["2027-01-10", null]],
    ["cierran en no más de 15 días", [null, "2027-01-15"]],
    ["no menos de 15 días", ["2027-01-15", null]],
    ["que no cierren en menos de 15 días", ["2027-01-15", null]],
    ["no cierran en 15 días", ["2027-01-16", null]],
    ["que no cierran antes del 20 de enero", ["2027-01-20", null]],
    ["que no cierren este mes", ["2027-01-01", null]],
    ["menos las que cierran esta semana", ["2027-01-04", null]],
    ["no quiero ver las que cierran en menos de 10 días", ["2027-01-10", null]],
    ["cierran en al menos 15 días", ["2027-01-15", null]],
    ["menos las de esta semana", ["2027-01-04", null]],
    ["menos las de menos de 15 días", ["2027-01-15", null]],
    ["cierran desde mañana", ["2027-01-01", null]],
    ["cierran hasta mañana", [null, "2027-01-01"]],
    ["cierran hoy o mañana", [null, "2027-01-01"]],
    ["cierran pasado mañana", ["2027-01-02", "2027-01-02"]],
    ["cierran antes del mes que viene", [null, "2026-12-31"]],
    // Dos límites de la misma fecha se cruzan.
    ["cierran desde hoy hasta el 15 de enero", ["2026-12-31", "2027-01-15"]],
    ["cierran la semana que viene, antes del viernes", ["2027-01-04", "2027-01-07"]],
    ["cierran en 15 días, antes del 10 de enero", [null, "2027-01-09"]],
    ["este mes", [null, "2026-12-31"]],
    ["en febrero", ["2027-02-01", "2027-02-28"]],
    ["desde el 3 de enero hasta el 9 de enero", ["2027-01-03", "2027-01-09"]],
    ["después del 15 de marzo", ["2027-03-15", null]],
    // Antes de hoy no hay nada en plazo: es el del año que viene, como con cualquier día pasado.
    ["antes del 31 de diciembre", [null, "2027-12-30"]],
    ["antes del 1 de enero", [null, "2026-12-31"]],
    // Hoy es jueves: el próximo es el primero que venga, hoy incluido.
    ["que cierren el viernes", ["2027-01-01", "2027-01-01"]],
    ["el jueves", ["2026-12-31", "2026-12-31"]],
    ["antes del jueves", [null, "2027-01-06"]],
    ["hasta el miércoles", [null, "2027-01-06"]],
    ["el jueves que viene", ["2027-01-07", "2027-01-07"]],
    ["el próximo jueves", ["2027-01-07", "2027-01-07"]],
    ["desde el lunes hasta el viernes", ["2027-01-04", "2027-01-08"]],
    ["que cierren entre el lunes y el viernes", ["2027-01-04", "2027-01-08"]],
    // Con la fecha detrás, el día de la semana sobra.
    ["antes del viernes 15 de enero", [null, "2027-01-14"]],
    ["el martes, 12 de enero", ["2027-01-12", "2027-01-12"]],
    ["entre el lunes 4 de enero y el viernes 8 de enero", ["2027-01-04", "2027-01-08"]],
    ["entre el 3 y el 9 de enero", ["2027-01-03", "2027-01-09"]],
    ["del 28 de diciembre al 8 de enero", ["2026-12-28", "2027-01-08"]],
    ["antes del 20 de enero de 2028", [null, "2028-01-19"]],
    ["del 28 de diciembre de 2027 al 8 de enero de 2028", ["2027-12-28", "2028-01-08"]],
    ["cierran en un mes", [null, "2027-01-30"]],
    ["de aquí a un mes", [null, "2027-01-30"]],
    ["cierran antes de un mes", [null, "2027-01-29"]],
    ["dentro de dos semanas", [null, "2027-01-14"]],
    ["en más de dos meses", ["2027-03-03", null]],
    ["próximas tres semanas", [null, "2027-01-21"]],
    ["en un mes y medio", [null, "2027-02-15"]],
    ["este fin de semana", ["2027-01-02", "2027-01-03"]],
    ["el fin de semana que viene", ["2027-01-09", "2027-01-10"]],
    ["este trimestre", [null, "2026-12-31"]],
    ["el próximo trimestre", ["2027-01-01", "2027-03-31"]],
    ["el año que viene", ["2027-01-01", "2027-12-31"]],
  ])("el plazo de «%s»", (frase, esperado) => {
    expect(cierre(frase)).toEqual(esperado);
    expect(lee(frase).filtros.q).toBe("");
  });

  it.each([
    // Todos los días menos uno no es un tramo.
    ["que no cierren el viernes", [null, null]],
    ["que no cierren entre el 3 y el 9 de enero", [null, null]],
    ["que no cierren entre el lunes y el viernes", [null, null]],
    ["cierran en enero, cierran en marzo", ["2027-01-01", "2027-01-31"], "cierran en marzo"],
    ["a finales de mes", [null, null]],
    ["el primer trimestre de 2027", [null, null]],
    ["la última semana de enero", [null, null]],
    ["la última semana del año", [null, null]],
    ["el último día del mes", [null, null]],
    ["publicadas en el último trimestre de 2025", [null, null]],
    ["los últimos 3 meses de 2026", [null, null]],
    ["a fin de mes", [null, null]],
    ["cierran antes de fin de mes", [null, null]],
    ["cierran antes del 15", [null, null]],
    ["en un par de semanas", [null, null]],
    ["en unos días", [null, null]],
    ["publicadas antes de un mes", [null, null]],
    ["antes del 20/01", [null, null]],
    ["hasta el 20/01/2027", [null, null]],
    ["antes del 20.01.2027", [null, null]],
    ["cierran el 20/01", [null, null]],
  ])("un plazo que no cabe en un tramo se dice, y no se busca: «%s»", (frase, esperado, noEntiendo = frase) => {
    expect(cierre(frase)).toEqual(esperado);
    expect(lee(frase)).toMatchObject({ noEntiendo, filtros: { q: "" } });
  });

  it("«servicios en 2027», entre las abiertas, es cuándo se prestan", () => {
    expect(cierre("servicios en 2027")).toEqual([null, null]);
    expect(lee("servicios en 2027").filtros.q).toBe("2027");
  });

  it("el «o menos» de un importe no niega el plazo que lleva detrás", () => {
    expect(cierre("100 mil euros o menos en 15 días")).toEqual([null, "2027-01-15"]);
  });

  it.each(["en menos de 15 días SAP", "en 15 días o menos SAP", "no en 15 días SAP"])(
    "el «menos» de un plazo no deja fuera lo que viene detrás: «%s»",
    (frase) => {
      expect(lee(frase).filtros).toMatchObject({ q: "", cortes: { tecnologia: { si: ["SAP"], no: [] } } });
    },
  );

  it("entiende los ejemplos que se enseñan: solo el último se busca como texto", () => {
    expect(EJEMPLOS.map((ejemplo) => lee(ejemplo).filtros.q)).toEqual(["", "", "", "", "mantenimiento aplicaciones"]);
  });

  describe("abiertas o cerradas", () => {
    const entre = (frase: string, plazo: Plazo) => {
      const leida = leerFrase(frase, TERMINOS, HOY, plazo);
      return leida.filtros.tramos.cierre.map((d) => d && diaDeNumero(d));
    };

    it.each([
      ["SAP cerradas en 2025", "abiertas", "cerradas"],
      ["SAP abiertas", "cerradas", "abiertas"],
      ["adjudicadas este año", "abiertas", "cerradas"],
      // Entre todas ya están las adjudicadas; «cerradas» sí pide quitar las demás.
      ["adjudicadas este año", "todas", null],
      ["las cerradas de Aragón", "todas", "cerradas"],
      ["SAP en Madrid", "cerradas", null],
      // De las abiertas no cerró ninguna entonces.
      ["SAP en diciembre de 2024", "abiertas", "cerradas"],
      ["SAP en diciembre de 2024", "todas", null],
      ["SAP no cerradas", "todas", "abiertas"],
      ["SAP abiertas y cerradas", "abiertas", "todas"],
      ["SAP, también las cerradas", "abiertas", "todas"],
      ["SAP abiertas y también las cerradas", "abiertas", "todas"],
      ["SAP cerradas y también las abiertas", "abiertas", "todas"],
      ["SAP abiertas, incluidas las cerradas", "abiertas", "todas"],
      ["abiertas, no cerradas", "todas", "abiertas"],
      ["SAP menos las cerradas este año", "abiertas", null],
      // Se niega la fecha, no que hayan cerrado.
      ["SAP menos las cerradas este año", "cerradas", null],
      ["SAP menos las cerradas este año", "todas", null],
      // Son los procedimientos.
      ["procedimientos abiertos", "cerradas", null],
    ] as const)("«%s», mirando las %s, pide %s", (frase, actual, pedido) => {
      expect(leerFrase(frase, TERMINOS, HOY, actual).plazo).toBe(pedido);
    });

    it("«adjudicadas» acota por su fecha, y pide que haya ganadora", () => {
      const { filtros } = lee("SAP adjudicadas en los últimos 90 días");
      expect(filtros.q).toBe("");
      expect(filtros.cortes.adjudicatario).toEqual({ si: [], no: [SIN_DATO] });
      expect(filtros.tramos.adjudicacion).toEqual([HOY - 90, null]);
      expect(filtros.tramos.cierre).toEqual([null, null]);
    });

    it.each([
      ["SAP cerradas en 2025", ["2025-01-01", "2025-12-31"]],
      ["cerradas en los últimos 30 días", ["2026-12-01", "2026-12-31"]],
      ["cerradas este año", ["2026-01-01", "2026-12-31"]],
      ["que cerraron ayer", ["2026-12-30", "2026-12-30"]],
      ["cerradas hace más de 15 días", [null, "2026-12-15"]],
      ["cerradas de SAP en los últimos 30 días", ["2026-12-01", "2026-12-31"]],
      ["cerradas desde el 1 de enero de 2024", ["2024-01-01", null]],
      ["cerradas del 1 de marzo al 3 de abril de 2025", ["2025-03-01", "2025-04-03"]],
      ["cerradas desde el 1 de octubre hasta hoy", ["2026-10-01", "2026-12-31"]],
      ["cerradas desde el 1 de octubre hasta el 31 de diciembre de 2025", ["2025-10-01", "2025-12-31"]],
      ["cerradas desde el 1 de enero de 2024 hasta el 30 de junio", ["2024-01-01", "2024-06-30"]],
      ["cerradas del 1 de diciembre de 2024 al 15 de enero", ["2024-12-01", "2025-01-15"]],
      ["cerradas desde el 1 de enero al 31 de marzo", ["2026-01-01", "2026-03-31"]],
      ["cerradas desde el 1 de marzo al 30 de junio de 2025", ["2025-03-01", "2025-06-30"]],
      ["cerradas del 1 de enero hasta el 31 de marzo", ["2026-01-01", "2026-03-31"]],
      // Las abiertas también, que cierran después.
      ["también las cerradas este mes", ["2026-12-01", null]],
      ["abiertas y cerradas desde el 1 de octubre hasta hoy", ["2026-10-01", null]],
      ["cerradas este año hasta el 30 de junio", ["2026-01-01", "2026-06-30"]],
      ["cerradas antes de este año", [null, "2025-12-31"]],
      ["que no cerraron este mes", [null, "2026-11-30"]],
    ])("el cierre de «%s»", (frase, esperado) => {
      expect(entre(frase, "abiertas")).toEqual(esperado);
      expect(lee(frase).filtros.q).toBe("");
    });

    it.each([
      ["adjudicadas en diciembre", "adjudicacion", ["2026-12-01", "2026-12-31"]],
      ["que se adjudicaron en enero", "adjudicacion", ["2026-01-01", "2026-01-31"]],
      ["adjudicadas desde el 15 de marzo", "adjudicacion", ["2026-03-15", null]],
      ["adjudicadas desde el 15 de marzo hasta el 1 de junio", "adjudicacion", ["2026-03-15", "2026-06-01"]],
      ["adjudicadas antes del 1 de junio", "adjudicacion", [null, "2026-05-31"]],
      ["adjudicadas entre el 3 y el 9 de enero", "adjudicacion", ["2026-01-03", "2026-01-09"]],
      ["adjudicadas en diciembre de 2024", "adjudicacion", ["2024-12-01", "2024-12-31"]],
      ["adjudicadas el lunes", "adjudicacion", ["2026-12-28", "2026-12-28"]],
      ["adjudicadas hace menos de 30 días", "adjudicacion", ["2026-12-02", null]],
      // Aunque el verbo no vaya pegado a la fecha.
      ["adjudicadas de SAP en diciembre", "adjudicacion", ["2026-12-01", "2026-12-31"]],
      ["adjudicadas de SAP en los últimos 90 días", "adjudicacion", ["2026-10-02", null]],
      ["adjudicadas de SAP en 2025", "adjudicacion", ["2025-01-01", "2025-12-31"]],
      ["adjudicadas de SAP este año", "adjudicacion", ["2026-01-01", "2026-12-31"]],
      ["adjudicadas de SAP ayer", "adjudicacion", ["2026-12-30", "2026-12-30"]],
      ["que no se publicaron en los últimos 7 días", "publicacion", [null, "2026-12-23"]],
      ["publicadas en noviembre", "publicacion", ["2026-11-01", "2026-11-30"]],
      ["publicadas desde el 1 de octubre hasta el 9 de octubre", "publicacion", ["2026-10-01", "2026-10-09"]],
      ["publicadas ayer", "publicacion", ["2026-12-30", "2026-12-30"]],
      ["publicadas hoy o ayer", "publicacion", ["2026-12-30", null]],
      ["publicadas el fin de semana", "publicacion", ["2026-12-26", "2026-12-27"]],
      ["publicadas el fin de semana pasado", "publicacion", ["2026-12-26", "2026-12-27"]],
      ["publicadas desde ayer", "publicacion", ["2026-12-30", null]],
      ["publicadas hasta ayer", "publicacion", [null, "2026-12-30"]],
      ["publicadas antes de este mes", "publicacion", [null, "2026-11-30"]],
      ["publicadas desde el 1 de diciembre hasta hoy", "publicacion", ["2026-12-01", "2026-12-31"]],
      ["publicadas este año hasta el 30 de junio", "publicacion", ["2026-01-01", "2026-06-30"]],
      ["adjudicadas de SAP desde el 1 de diciembre hasta hoy", "adjudicacion", ["2026-12-01", "2026-12-31"]],
      ["en 2025 adjudicadas", "adjudicacion", ["2025-01-01", "2025-12-31"]],
    ] as const)("«%s» es su fecha de %s, y mira atrás aunque se miren todas", (frase, fecha, esperado) => {
      for (const plazo of ["abiertas", "todas", "cerradas"] as const) {
        const { q, tramos } = leerFrase(frase, TERMINOS, HOY, plazo).filtros;
        expect(tramos[fecha].map((dia) => dia && diaDeNumero(dia))).toEqual(esperado);
        expect(tramos.cierre).toEqual([null, null]);
        expect(q).toBe("");
      }
    });

    describe("«adjudicadas a» una empresa", () => {
      const empresas = [
        "INDRA SISTEMAS, S.A.",
        "Indra Soluciones, S.L.",
        "Indragás",
        "NTT DATA SPAIN, S.L.",
        "Uno, S.L.",
        "Oracle Ibérica, S.R.L.",
        "El Corte Inglés, S.A.",
        "GMV, Soluciones Globales, S.A.",
        "Compañía de Servicios de Madrid, S.L.",
        "Informática Graddo, S.L.",
        "UTE Indra-Accenture",
      ];
      const [indra, ntt, uno_, oracle, corte, gmv, compania] = [
        empresas.slice(0, 2),
        ...empresas.slice(3).map((empresa) => [empresa]),
      ];
      const grupos = Array.from({ length: 30 }, (_, i) => `Grupo ${i}`);
      const suyos = [
        ...TERMINOS,
        ...terminosDe(
          "adjudicatario",
          [...empresas, ...grupos].map((nombre) => uno(nombre)),
        ),
      ];
      const leida = (frase: string) => leerFrase(frase, suyos, HOY, "cerradas");

      it.each([
        ["adjudicadas a Indra", indra, ""],
        ["adjudicadas en 2025 a Indra en Aragón", indra, ""],
        ["adjudicadas en Madrid a Indra", indra, ""],
        ["SAP adjudicadas a indra, sin Madrid", indra, ""],
        ["adjudicadas a la empresa Indra", indra, ""],
        ["adjudicadas a NTT Data para sanidad", ntt, "sanidad"],
        ["adjudicadas a Indra sistemas", empresas.slice(0, 1), ""],
        ["adjudicadas a Indra Sistemas SA", empresas.slice(0, 1), ""],
        ["adjudicadas a Uno, S.L.", uno_, ""],
        // Ni la tecnología ni la comunidad: lo que sigue a la «a» es de quien ganó.
        ["adjudicadas a Oracle Ibérica", oracle, ""],
        ["adjudicadas a Compañía de Servicios de Madrid", compania, ""],
        ["adjudicadas a El Corte Inglés", corte, ""],
        ["adjudicadas al Corte Inglés", corte, ""],
        ["adjudicadas a GMV Soluciones Globales", gmv, ""],
        ["adjudicadas a Indra o a NTT Data", [...indra, ...ntt], ""],
        ["adjudicadas a Indra, NTT Data y Uno", [...indra, ...ntt, ...uno_], ""],
        ["adjudicadas a Indra, Uno y NTT Data", [...indra, ...uno_, ...ntt], ""],
        ["adjudicadas solo a Oracle Ibérica", oracle, ""],
        ["adjudicadas en Madrid, a Indra", indra, ""],
        ["adjudicadas en Madrid a la UTE Indra", empresas.slice(-1), ""],
        ["adjudicadas de mantenimiento a Indra", indra, "mantenimiento"],
        ["adjudicadas con migración a la nube a Indra", indra, "migración nube"],
        // Un artículo que no es del nombre habla de otra cosa; el de la empresa, no.
        ["adjudicadas de apoyo a la informática a Indra", indra, "apoyo informática"],
        ["adjudicadas de mantenimiento a la empresa Indra", indra, "mantenimiento"],
        ["adjudicadas de mantenimiento al Corte Inglés", corte, "mantenimiento"],
        // También empieza así el nombre de una empresa.
        ["adjudicadas a Indra, informática", indra, "informática"],
      ])("«%s»: las que se llaman así", (frase, quienes, q) => {
        const { filtros } = leida(frase);
        expect(filtros.cortes.adjudicatario).toEqual({ si: quienes, no: [] });
        expect(filtros.cortes.tecnologia.si).toEqual(frase.startsWith("SAP") ? ["SAP"] : []);
        expect(filtros.q).toBe(q);
      });

      it("tras una coma, lo que ya es otra cosa no es una empresa", () => {
        const { cortes } = leida("adjudicadas a Indra, Oracle, Aragón").filtros;
        expect([cortes.adjudicatario.si, cortes.tecnologia.si, cortes.ccaa.si]).toEqual([
          indra,
          ["ORACLE"],
          ["Aragón"],
        ]);
      });

      it.each([
        ["no adjudicadas a Indra", { si: [], no: indra }],
        ["SAP menos las adjudicadas a Indra", { si: [], no: indra }],
        ["sin contar las adjudicadas a Indra ni a NTT Data", { si: [], no: [...indra, ...ntt] }],
        ["adjudicadas pero no a Indra", { si: [], no: [...indra, SIN_DATO] }],
        ["no adjudicadas", { si: [SIN_DATO], no: [] }],
        ["SAP que no se adjudicaron a Indra", { si: [], no: indra }],
      ])("«%s» las deja fuera", (frase, esperado) => {
        const { filtros } = leida(frase);
        expect(filtros.cortes.adjudicatario).toEqual(esperado);
        expect(filtros.q).toBe("");
      });

      it("«no adjudicadas» no niega lo que lleva detrás", () => {
        const { ccaa, tecnologia, adjudicatario } = leida("no adjudicadas de SAP en Madrid").filtros.cortes;
        expect([tecnologia, ccaa]).toEqual([
          { si: ["SAP"], no: [] },
          { si: ["Comunidad de Madrid"], no: [] },
        ]);
        expect(adjudicatario).toEqual({ si: [SIN_DATO], no: [] });
      });

      it.each(["SAP menos las adjudicadas este año a Indra", "SAP menos las adjudicadas a Indra este año"])(
        "«%s» son dos cosas a la vez: la fecha no se entiende",
        (frase) => {
          const { filtros, noEntiendo } = leida(frase);
          expect(filtros.cortes.adjudicatario).toEqual({ si: [], no: indra });
          expect([filtros.tramos.adjudicacion, filtros.q, noEntiendo]).toEqual([[null, null], "", "este año"]);
        },
      );

      it.each([
        "SAP menos las adjudicadas ayer",
        "SAP no adjudicadas en 2025",
        "SAP no adjudicadas desde el 1 de diciembre hasta hoy",
      ])("«%s»: aunque la fecha no quepa, no pide las adjudicadas", (frase) => {
        expect(leida(frase).filtros.cortes.adjudicatario).toEqual({ si: [SIN_DATO], no: [] });
      });

      it("la «a» de otra cosa no nombra a nadie", () => {
        const { filtros } = leida("migración a Indra adjudicadas");
        expect(filtros).toMatchObject({ q: "migración Indra", cortes: { adjudicatario: { si: [], no: [SIN_DATO] } } });
      });

      it.each(["adjudicadas a Grupo", "adjudicadas a Nadie"])("«%s» no dice cuál: se busca como texto", (frase) => {
        const { filtros } = leida(frase);
        expect(filtros.cortes.adjudicatario).toEqual({ si: [], no: [SIN_DATO] });
        expect(filtros.q).toBe(frase.split(" ").at(-1));
      });

      it("dicho después de «adjudicadas», ya no hace falta pedir que haya alguna", () => {
        const antes = leida("adjudicadas").filtros;
        expect(antes.cortes.adjudicatario.no).toEqual([SIN_DATO]);
        const { adjudicatario } = sumarLectura(antes, leida("adjudicadas a Indra")).cortes;
        expect(adjudicatario).toEqual({ si: empresas.slice(0, 2), no: [] });
      });
    });

    it("cada fecha, la de su verbo", () => {
      const { tramos } = lee("SAP publicadas en los últimos 7 días que cierren antes del 20 de enero").filtros;
      expect(tramos.publicacion).toEqual([HOY - 7, null]);
      expect(tramos.cierre.map((d) => d && diaDeNumero(d))).toEqual([null, "2027-01-19"]);
      const sinVerbo = lee("publicadas en los últimos 7 días, antes del 20 de enero").filtros.tramos;
      expect(sinVerbo.cierre.map((d) => d && diaDeNumero(d))).toEqual([null, "2027-01-19"]);
      const iguales = lee("publicadas en noviembre que cierran en enero").filtros.tramos;
      expect([...iguales.publicacion, ...iguales.cierre].map((d) => d && diaDeNumero(d))).toEqual([
        "2026-11-01",
        "2026-11-30",
        "2027-01-01",
        "2027-01-31",
      ]);
    });

    it.each(["abiertas", "cerradas", "todas"] as const)(
      "entre las %s, una fecha negada pide lo contrario o no se entiende, y lo de alrededor no la cambia",
      (plazo) => {
        const FECHAS = [
          ...["hoy", "ayer", "mañana", "desde ayer", "hasta mañana", "esta semana", "este mes", "antes de este mes"],
          ...["en 2025", "en 15 días", "en más de 15 días", "en los últimos 30 días", "el viernes", "en enero"],
          ...["entre el lunes y el viernes", "del 3 al 9 de enero", "antes del 20 de enero", "desde el 20 de enero"],
          ...["desde el 3 de enero hasta el 9 de enero", "desde el 1 de diciembre hasta hoy"],
          "este año hasta el 30 de junio",
        ];
        const leer = (frase: string) => leerFrase(frase, TERMINOS, HOY, plazo);
        for (const verbo of ["cierran", "cerradas", "publicadas", "adjudicadas", ""]) {
          for (const frase of FECHAS.map((fecha) => `${verbo} ${fecha}`.trim())) {
            const { filtros, noEntiendo } = leer(frase);
            const { q, tramos } = filtros;
            expect(leer(`SAP ${frase} en Madrid`), frase).toMatchObject({ noEntiendo, filtros: { q, tramos } });
            const negada = leer(`que no ${frase}`);
            for (const m of ["cierre", "publicacion", "adjudicacion"] as const) {
              const [[a, b], [c, d]] = [tramos[m], negada.filtros.tramos[m]];
              if ((a ?? b) == null || (c ?? d) == null) continue;
              const comun = Math.min(b ?? Infinity, d ?? Infinity) - Math.max(a ?? -Infinity, c ?? -Infinity);
              expect(comun, `«que no ${frase}» repite días`).toBeLessThan(0);
            }
            const acota = Object.values(negada.filtros.tramos).some((tramo) => tramo.some((dia) => dia != null));
            expect(acota || negada.noEntiendo !== "", `«que no ${frase}» se pierde`).toBe(true);
            expect(negada.filtros.q, `«que no ${frase}» se busca`).toBe("");
          }
        }
      },
    );

    it("un límite que no cabe no se entiende entero: «el 30 de junio» no es «hasta el 30 de junio»", () => {
      const frase = "adjudicadas este año hasta el 30 de junio";
      const { filtros, noEntiendo } = leerFrase(frase, TERMINOS, HOY + 1, "cerradas");
      expect([noEntiendo, filtros.q, filtros.tramos.cierre]).toEqual(["hasta el 30 de junio", "", [null, null]]);
    });

    it("un verbo con su propia fecha detrás no se la da a la de antes", () => {
      const { q, tramos } = leerFrase("SAP en 2025 publicadas en diciembre", TERMINOS, HOY, "cerradas").filtros;
      expect([tramos.cierre, tramos.publicacion].map((t) => t.map((d) => d && diaDeNumero(d)))).toEqual([
        ["2025-01-01", "2025-12-31"],
        ["2026-12-01", "2026-12-31"],
      ]);
      expect(q).toBe("");
    });

    it("«que no cierren en 15 días», entre todas, son las que cierran después", () => {
      expect(entre("que no cierren en 15 días", "todas")).toEqual(["2027-01-16", null]);
    });

    it.each([
      ["SAP menos las cerradas este año", "todas", "menos las cerradas este año", null],
      ["SAP menos las cerradas este año", "abiertas", "menos las cerradas este año", null],
      ["SAP, también las cerradas en 2025", "abiertas", "cerradas en 2025", "todas"],
    ] as const)("«%s», mirando las %s, no cabe en un tramo: no se entiende", (frase, actual, noEntiendo, pedido) => {
      const leida = leerFrase(frase, TERMINOS, HOY, actual);
      expect(leida).toMatchObject({ noEntiendo, plazo: pedido, filtros: { q: "", tramos: { cierre: [null, null] } } });
    });

    it.each(["plazo", "en plazo", "abiertas"])(
      "«%s hasta el 20» es el cierre, aunque se hable de otra fecha",
      (dicho) => {
        const { publicacion, cierre: plazo } = lee(`publicadas desde el lunes, ${dicho} hasta el 20 de enero`).filtros
          .tramos;
        expect([...publicacion, ...plazo].map((d) => d && diaDeNumero(d))).toEqual([
          "2026-12-28",
          null,
          null,
          "2027-01-20",
        ]);
      },
    );

    it.each([
      ["publicadas este mes, plazo del 10 al 20 de enero", "2026-12-01"],
      ["publicadas este mes con plazo entre el 10 y el 20 de enero", "2026-12-01"],
      ["publicadas desde el lunes, plazo desde el 10 hasta el 20 de enero", "2026-12-28"],
      ["publicadas desde el 1 de diciembre y abiertas del 10 al 20 de enero", "2026-12-01"],
    ])("«%s»: el tramo es del plazo, no de la publicación", (frase, desde) => {
      const { q, tramos } = lee(frase).filtros;
      expect([...tramos.publicacion, ...tramos.cierre].map((d) => d && diaDeNumero(d))).toEqual([
        desde,
        null,
        "2027-01-10",
        "2027-01-20",
      ]);
      expect(q).toBe("");
    });

    it.each([
      ["en enero", ["2026-01-01", "2026-01-31"]],
      // El último que hubo es este.
      ["en diciembre", ["2026-12-01", "2026-12-31"]],
      ["en 30 días", ["2026-12-01", "2026-12-31"]],
      ["hace más de 15 días", [null, "2026-12-15"]],
      ["desde el 15 de marzo", ["2026-03-15", null]],
      ["antes del 1 de junio", [null, "2026-05-31"]],
      ["del 28 de diciembre al 8 de enero", ["2025-12-28", "2026-01-08"]],
      ["el lunes", ["2026-12-28", "2026-12-28"]],
      ["desde el lunes hasta el miércoles", ["2026-12-28", "2026-12-30"]],
      ["esta semana", ["2026-12-28", "2027-01-03"]],
      ["este mes", ["2026-12-01", "2026-12-31"]],
    ])("entre las cerradas, «%s» mira atrás", (frase, esperado) => expect(entre(frase, "cerradas")).toEqual(esperado));
  });

  it("lo que no entiende se busca como texto, con sus tildes", () => {
    expect(lee("SAP con migración a S/4HANA en Aragón").filtros.q).toBe("migración S/4HANA");
    expect(lee("licitaciones de SAP").filtros.q).toBe("");
    expect(lee("menos de 3 técnicos").filtros.q).toBe("3 técnicos");
  });
});

describe("completar lo que se escribe", () => {
  const propone = (frase: string, peso = () => 0) => completar(frase, TERMINOS, peso).map(({ valor }) => valor);

  it("propone por el final de la frase y dice desde dónde se sustituye", () => {
    expect(completar("SAP en arag", TERMINOS, () => 0)).toEqual([{ d: "ccaa", valor: "Aragón", desde: 7 }]);
  });

  it("primero lo que empieza así, y el trozo más largo que case", () => {
    expect(propone("ma")).toEqual(["Comunidad de Madrid", "Ayuntamiento de Madrid"]);
    expect(propone("ayuntamiento de ma")[0]).toBe("Ayuntamiento de Madrid");
  });

  it("no propone lo que ya está escrito entero, ni con una letra o una palabra vacía", () => {
    expect([propone("sap"), propone("s"), propone("de"), propone("")]).toEqual([[], [], [], []]);
  });
});

describe("sumar a lo que ya había", () => {
  const antes = conValor(conTramo(SIN_FILTROS, "importe", [1e5, null]), "ccaa", "Aragón", "solo");

  it("añade, sustituye el tramo y lo último dicho manda", () => {
    const f = sumarLectura(antes, lee("cataluña sin aragón, menos de 50 mil"));
    expect(f.cortes.ccaa).toEqual({ si: ["Cataluña"], no: ["Aragón"] });
    expect(f.tramos.importe).toEqual([null, 50_000]);
  });

  it("el texto nuevo sustituye al de antes, y sin texto nuevo se queda el que había", () => {
    const conTexto = { ...antes, q: "salesfroce" };
    expect(sumarLectura(conTexto, lee("licencias")).q).toBe("licencias");
    expect(sumarLectura(conTexto, lee("en Cataluña")).q).toBe("salesfroce");
  });

  it("«solo» deja fuera lo de antes en esa columna y respeta las demás", () => {
    const f = sumarLectura(antes, lee("solo Cataluña"));
    expect(f.cortes.ccaa.si).toEqual(["Cataluña"]);
    expect(f.tramos.importe).toEqual([1e5, null]);
    // La provincia que hubiera también se suma al lugar: con «solo», se va.
    const conHuesca = conValor(SIN_FILTROS, "provincia", "Huesca", "alterna");
    expect(sumarLectura(conHuesca, lee("solo Cataluña")).cortes.provincia.si).toEqual([]);
  });
});

describe("el titular", () => {
  const caben = (ancho: number, consulta: string, inicio = "62 licitaciones abiertas") =>
    trozosQueCaben(trozos(estadoDeConsulta(consulta).filtros, rotulo, HOY), inicio, ancho);

  it("solo lleva los filtros que caben en dos líneas, contando con que cada uno salta entero", () => {
    expect(caben(440, "tecnologia=SAP&ccaa=Madrid")).toBe(2);
    // El importe también cabría, pero no el «y 1 más» de detrás.
    expect(caben(440, "tecnologia=SAP&ccaa=Madrid&importe_min=100000")).toBe(3);
    expect(caben(440, "tecnologia=SAP&ccaa=Madrid&importe_min=100000&score_min=60")).toBe(2);
    expect(caben(900, "tecnologia=SAP&ccaa=Madrid&importe_min=100000&score_min=60")).toBe(4);
    // El arranque también ocupa.
    expect(caben(440, "ccaa=Cataluña&importe_min=100000", "3 licitaciones abiertas")).toBe(2);
    expect(caben(300, "ccaa=Cataluña&importe_min=100000", "45.227 licitaciones cerradas")).toBe(1);
  });

  it("uno que no cabe en una línea sale igual, y detrás queda sitio para decir cuántos faltan", () => {
    const largo = "organo=JUNTA DE GOBIERNO DEL AYUNTAMIENTO DE SANTA CRUZ DE TENERIFE";
    expect(caben(440, largo)).toBe(1);
    expect(caben(440, `${largo}&score_min=60`)).toBe(1);
  });

  it("dice menos de lo que se arrastra y hasta lo que se escribe", () => {
    expect(enPalabras(conTramo(SIN_FILTROS, "importe", [null, 199_999.99]))).toBe("de menos de 200 mil €");
    expect(enPalabras(conTramo(SIN_FILTROS, "importe", [123_456, null]))).toBe("de 123.456 € o más");
  });

  it("un tramo abierto por los dos lados no acota, y «hasta hoy» no es «hoy»", () => {
    for (const m of MAGNITUDES) expect(tramoEnPalabras(m, [null, null], HOY)).toBe("sin acotar");
    expect(enPalabras(conTramo(SIN_FILTROS, "publicacion", [null, HOY]))).toBe("publicadas hasta el 31 dic");
    expect(enPalabras(conTramo(SIN_FILTROS, "publicacion", [HOY, HOY]))).toBe("publicadas hoy");
  });

  it("una provincia de la comunidad elegida la acota; de otra, se suma", () => {
    const f = conValor(conValor(SIN_FILTROS, "ccaa", "Cataluña", "alterna"), "provincia", "Barcelona", "alterna");
    const dicen = (comunidad: string) =>
      trozos(f, rotulo, HOY, new Map([["Barcelona", comunidad]])).map((t) => `${t.union} ${t.texto}`);
    expect(dicen("Cataluña")).toEqual(["en Cataluña", "solo en Barcelona"]);
    expect(dicen("Aragón")).toEqual(["en Cataluña", "o en Barcelona"]);
  });

  it("si unas provincias acotan y otras se suman, o si otra comunidad va entera, dice de cuál es cada cosa", () => {
    const comunidadDe = new Map([
      ["Barcelona", "Cataluña"],
      ["Girona", "Cataluña"],
      ["Huesca", "Aragón"],
    ]);
    const dicen = (consulta: string) =>
      trozos(estadoDeConsulta(consulta).filtros, rotulo, HOY, comunidadDe).map((t) => `${t.union} ${t.texto}`.trim());
    expect(dicen("ccaa=Madrid,Cataluña&provincia=Barcelona")).toEqual([
      "en Madrid o Cataluña",
      "de Cataluña solo en Barcelona",
    ]);
    expect(dicen("ccaa=Cataluña&provincia=Huesca,Barcelona,Girona")).toEqual([
      "en Cataluña",
      "solo en Barcelona o Girona, o en Huesca",
    ]);
    expect(dicen("ccaa=Cataluña&provincia=Barcelona&vacios=provincia")).toEqual([
      "en Cataluña",
      "solo en Barcelona o sin provincia",
    ]);
    // Con otras que se suman, las que no dicen su provincia pueden ser también de su comunidad.
    expect(dicen("ccaa=Cataluña&provincia=Barcelona,Huesca&vacios=provincia")).toEqual([
      "en Cataluña",
      "solo en Barcelona, o en Huesca o sin provincia",
    ]);
    expect(dicen("vacios=provincia")).toEqual(["sin provincia"]);
  });

  it("suelto, cada filtro se entiende sin la frase, y el texto no lleva unas comillas dentro de otras", () => {
    const f = { ...conTramo(conValor(SIN_FILTROS, "ccaa", "Aragón", "excluye"), "score", [50, null]), q: "viernes" };
    const puestos = trozos(f, rotulo, HOY);
    expect(puestos.map(enCorto)).toEqual(["fuera de Aragón", "Score 50 o más", "«viernes»"]);
    expect(quitarEnPalabras(puestos[0])).toBe("Quitar «fuera de Aragón»");
    expect(quitarEnPalabras(puestos[2])).toBe("Quitar el texto «viernes»");
  });

  it("abrevia las listas largas y nombra lo que no trae dato", () => {
    const f = ["A", "B", "C", "D"].reduce((acc, v) => conValor(acc, "ccaa", v, "alterna"), SIN_FILTROS);
    expect(enPalabras(f)).toBe("en A, B o 2 más");
    expect(enPalabras(conValor(SIN_FILTROS, "tecnologia", SIN_DATO, "solo"))).toBe("sin tecnología identificada");
    // Así enlaza Mercado a las que están en plazo.
    expect(enPalabras(conValor(SIN_FILTROS, "tecnologia", SIN_DATO, "excluye"))).toBe("con tecnología identificada");
  });
});
