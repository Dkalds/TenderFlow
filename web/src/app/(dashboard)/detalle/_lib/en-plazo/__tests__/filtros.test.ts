import { describe, expect, it } from "vitest";
import {
  conSinDato,
  conTramo,
  conValor,
  diaNumero,
  pasa,
  puestos,
  SIN_DATO,
  SIN_FILTROS,
  sinDecirProvincia,
  sinPuesto,
  type Columna,
  type Filtros,
} from "../filtros";
import { escalaDe } from "../escalas";
import { escribirFiltros, leerFiltros, PARAMETROS_FILTROS } from "../filtros-url";
import { casillasDe, repartoDe, tramoEntre, tramoMovido, valoresALaVista, valoresDe } from "../repartos";
import { FILAS, HOY, ids, LUGARES } from "./fixtures";

const quedan = (filtros: Filtros, salvo?: Columna) => ids(FILAS.filter((f) => pasa(f, filtros, salvo)));
const deUrl = (url: string) => {
  const params = new URLSearchParams(url);
  return leerFiltros((p) => params.get(p));
};

describe("filtrar", () => {
  it("dentro, uno cualquiera de los elegidos; fuera, ninguno", () => {
    const sap = conValor(SIN_FILTROS, "tecnologia", "SAP", "alterna");
    expect(quedan(sap)).toBe("ab");
    expect(quedan(conValor(sap, "tecnologia", "MICROSOFT", "alterna"))).toBe("abc");
    expect(quedan(conValor(sap, "tecnologia", "ORACLE", "excluye"))).toBe("b");
  });

  it("un valor no está dentro y fuera a la vez", () => {
    const fuera = conValor(SIN_FILTROS, "ccaa", "Cataluña", "excluye");
    expect(quedan(fuera)).toBe("bd");
    expect(conValor(fuera, "ccaa", "Cataluña", "solo").cortes.ccaa).toEqual({ si: ["Cataluña"], no: [] });
    expect(quedan(conValor(fuera, "ccaa", "Cataluña", "excluye"))).toBe("abcd");
  });

  it("lo que no trae el dato también se elige", () => {
    expect(quedan(conValor(SIN_FILTROS, "tecnologia", SIN_DATO, "solo"))).toBe("d");
  });

  it("los dos extremos de un tramo entran, y sin importe solo si se pide", () => {
    const hasta = conTramo(SIN_FILTROS, "importe", [5_000, 100_000]);
    expect(quedan(hasta)).toBe("ad");
    const conSin = conSinDato(hasta, "importe", true);
    expect(quedan(conSin)).toBe("acd");
    expect(conSinDato(conSin, "importe", false)).toEqual(hasta);
    expect(conTramo(conSin, "importe", [null, null])).toEqual(SIN_FILTROS);
  });

  it("sin acotar, solo las que no traen el importe; al acotarlo, dejan de ser solo esas", () => {
    const solo = conSinDato(SIN_FILTROS, "importe", true);
    expect(quedan(solo)).toBe("c");
    expect(puestos(solo)).toEqual([{ de: "importe" }]);
    expect(sinPuesto(solo, { de: "importe" })).toEqual(SIN_FILTROS);
    expect(quedan(conTramo(solo, "importe", [5_000, 100_000]))).toBe("ad");
  });

  it("el cierre cuenta el día de Madrid, no el de UTC", () => {
    // Las 22:30 UTC del 31 son las 23:30 en Madrid: todavía hoy.
    expect(quedan(conTramo(SIN_FILTROS, "cierre", [null, HOY]))).toBe("d");
  });

  it("quitar lo de dentro deja lo de fuera", () => {
    const f = conValor(conValor(SIN_FILTROS, "ccaa", "Cataluña", "alterna"), "ccaa", "Aragón", "excluye");
    expect(puestos(f)).toEqual([{ de: "ccaa" }, { de: "ccaa", fuera: true }]);
    expect(sinPuesto(f, { de: "ccaa" }).cortes.ccaa).toEqual({ si: [], no: ["Aragón"] });
  });
});

describe("la comunidad y la provincia son un solo filtro", () => {
  const elegir = (...valores: ["ccaa" | "provincia", string][]) =>
    valores.reduce((filtros, [d, valor]) => conValor(filtros, d, valor, "alterna"), SIN_FILTROS);
  const salen = (...valores: ["ccaa" | "provincia", string][]) =>
    ids(LUGARES.filter((fila) => pasa(fila, elegir(...valores))));

  it("una provincia acota la suya y se suma a las demás", () => {
    expect(salen(["ccaa", "Cataluña"])).toBe("bgx");
    expect(salen(["ccaa", "Cataluña"], ["provincia", "Barcelona"])).toBe("b");
    expect(salen(["ccaa", "Madrid"], ["provincia", "Barcelona"])).toBe("bm");
    expect(salen(["ccaa", "Cataluña"], ["ccaa", "Madrid"], ["provincia", "Barcelona"])).toBe("bm");
  });

  it("dice cuántas deja fuera por no decir su provincia, y eligiéndolo entran", () => {
    const barcelona = elegir(["ccaa", "Cataluña"], ["provincia", "Barcelona"]);
    expect(sinDecirProvincia(LUGARES, barcelona)).toEqual({ n: 1, comunidades: ["Cataluña"] });
    expect(salen(["ccaa", "Cataluña"], ["provincia", "Barcelona"], ["provincia", SIN_DATO])).toBe("bx");
    expect(sinDecirProvincia(LUGARES, conValor(barcelona, "provincia", SIN_DATO, "excluye"))).toBeNull();
    expect(sinDecirProvincia(LUGARES, elegir(["ccaa", "Cataluña"]))).toBeNull();
  });

  it("el número de cada sitio es el de las que salen al pulsarlo", () => {
    for (const puesto of [
      SIN_FILTROS,
      elegir(["ccaa", "Cataluña"]),
      elegir(["provincia", "Barcelona"]),
      elegir(["ccaa", "Madrid"], ["provincia", "Barcelona"]),
    ]) {
      for (const d of ["ccaa", "provincia"] as const) {
        for (const { valor, n, dentro } of valoresDe(LUGARES, puesto, d)) {
          const con = dentro ? puesto : conValor(puesto, d, valor, "alterna");
          const suyas = LUGARES.filter((fila) => fila.valores[d][0] === valor && pasa(fila, con));
          expect([d, valor, n]).toEqual([d, valor, suyas.length]);
        }
      }
    }
  });

  it("«solo» deja ese sitio y ninguno más, aunque el otro esté en la otra columna", () => {
    const quedan = (filtros: Filtros) => ids(LUGARES.filter((fila) => pasa(fila, filtros)));
    const puesto = elegir(["ccaa", "Madrid"], ["provincia", "Barcelona"]);
    expect(quedan(conValor(puesto, "ccaa", "Aragón", "solo"))).toBe("v");
    expect(quedan(conValor(puesto, "provincia", "Girona", "solo"))).toBe("g");
    // Las que no dicen su provincia, dentro de la comunidad que estuviera elegida.
    expect(quedan(conValor(elegir(["ccaa", "Cataluña"]), "provincia", SIN_DATO, "solo"))).toBe("x");
  });

  it("en la lista de provincias, primero las de la comunidad elegida", () => {
    const orden = (filtros: Filtros) => valoresDe(LUGARES, filtros, "provincia").map((v) => v.valor);
    expect(orden(SIN_FILTROS)[1]).toBe("Barcelona");
    expect(orden(elegir(["ccaa", "Madrid"]))[0]).toBe("Madrid");
  });
});

describe("la URL", () => {
  it("ida y vuelta, con comas en el órgano y el «sin dato» aparte", () => {
    let f = conValor(SIN_FILTROS, "organo", "Correos y Telégrafos, S.A.", "alterna");
    f = conValor(f, "organo", "Ayuntamiento de Vic", "alterna");
    f = conValor(f, "ccaa", SIN_DATO, "alterna");
    f = conValor(f, "ccaa", "Madrid", "excluye");
    f = conTramo(f, "cierre", [HOY, HOY + 7]);
    f = conSinDato(conTramo(f, "importe", [null, 199_999.99]), "importe", true);
    f = { ...f, q: "licencias", etiqueta: "7" };
    const sinImporte = conSinDato(SIN_FILTROS, "importe", true);
    expect(leerFiltros((p) => escribirFiltros(sinImporte)[p])).toEqual(sinImporte);
    const params = escribirFiltros(f);
    expect(Object.keys(params).sort()).toEqual([...PARAMETROS_FILTROS].sort());
    expect(params).toMatchObject({ ccaa: null, vacios: "ccaa", sin_ccaa: "Madrid", cierre_hasta: "2027-01-07" });
    expect(leerFiltros((p) => params[p])).toEqual(f);
  });

  it("sin filtros no deja nada en la URL", () => {
    expect(Object.values(escribirFiltros(SIN_FILTROS)).every((v) => v === null)).toBe(true);
    expect(deUrl("")).toEqual(SIN_FILTROS);
  });

  it("ignora lo que no es una cifra ni una fecha", () => {
    expect(deUrl("importe_min=abc&score_max=-3&cierre_desde=2027-02-31&fecha_desde=ayer")).toEqual(SIN_FILTROS);
  });

  it("entiende la provincia como se escribía en los enlaces de antes", () => {
    expect(deUrl("provincia=Valencia/València,Valencia").cortes.provincia.si).toEqual(["Valencia"]);
  });

  it("no le pide al servidor lo que rechazaría: una etiqueta que no es un número o un texto larguísimo", () => {
    expect(deUrl("etiqueta=abc")).toEqual(SIN_FILTROS);
    expect(deUrl(`q=${"a".repeat(300)}`).q).toHaveLength(200);
  });
});

describe("los repartos de la cabecera", () => {
  it("cuentan con los demás filtros y sin el de su columna", () => {
    const f = conValor(conValor(SIN_FILTROS, "tecnologia", "SAP", "solo"), "ccaa", "Cataluña", "solo");
    const tecnologias = Object.fromEntries(valoresDe(FILAS, f, "tecnologia").map((v) => [v.valor, [v.n, v.total]]));
    expect(tecnologias).toEqual({ SAP: [1, 2], ORACLE: [1, 1], MICROSOFT: [1, 1], [SIN_DATO]: [0, 1] });
  });

  it("con un texto buscado, solo cuentan las que casan, sin cambiar los valores que hay", () => {
    const sap = valoresDe(FILAS, SIN_FILTROS, "tecnologia", new Set(["b"])).find((v) => v.valor === "SAP")!;
    expect([sap.n, sap.total]).toEqual([1, 2]);
    const escala = escalaDe("importe", HOY, FILAS, String);
    const { total, ahora } = repartoDe(FILAS, SIN_FILTROS, "importe", escala, new Set(["b"]));
    expect([total, ahora].map((cubos) => cubos.reduce((a, b) => a + b))).toEqual([3, 1]);
  });

  it("lo excluido en la misma columna sí cuenta: dice las que saldrían al pulsar", () => {
    const f = conValor(SIN_FILTROS, "tecnologia", "ORACLE", "excluye");
    const sap = valoresDe(FILAS, f, "tecnologia").find((v) => v.valor === "SAP")!;
    expect(sap.n).toBe(quedan(conValor(f, "tecnologia", "SAP", "alterna")).length);
    // El excluido dice las que volverían.
    expect(valoresDe(FILAS, f, "tecnologia").find((v) => v.valor === "ORACLE")!.n).toBe(1);
  });

  it("mover un extremo no redondea el otro, que puede venir escrito a mano", () => {
    const escala = escalaDe("importe", HOY, FILAS, String);
    const escrito = [60_000, 130_000] as const; // tramos 5 (50 a 100 mil) y 6 (100 a 200 mil)
    expect(tramoMovido(escala, escrito, 1, 7)).toEqual([60_000, 499_999.99]);
    expect(tramoMovido(escala, escrito, 0, 3)).toEqual([10_000, 130_000]);
    // Al cruzarse, se dan la vuelta.
    expect(tramoMovido(escala, escrito, 0, 8)).toEqual([100_000, 999_999.99]);
    expect(tramoMovido(escala, [null, null], 0, 6)).toEqual([100_000, null]);
  });

  it("los valores no cambian de orden al filtrar, y el elegido se ve aunque sea el último", () => {
    const f = conValor(SIN_FILTROS, "tecnologia", "ORACLE", "solo");
    const orden = (filtros: Filtros) => valoresDe(FILAS, filtros, "tecnologia").map((v) => v.valor);
    expect(orden(f)).toEqual(orden(SIN_FILTROS));
    expect(valoresALaVista(valoresDe(FILAS, f, "tecnologia"), 2).map((v) => v.valor)).toEqual(["SAP", "ORACLE"]);
  });

  it("arrastrar sobre el importe acota lo que se ve, y se vuelve a pintar igual", () => {
    const escala = escalaDe("importe", HOY, FILAS, String);
    const tramo = tramoEntre(escala, 7, 6); // de 100 a 500 mil, arrastrado al revés
    expect(tramo).toEqual([100_000, 499_999.99]);
    expect(casillasDe(escala, tramo)).toEqual([6, 7]);
    expect(quedan(conTramo(SIN_FILTROS, "importe", tramo))).toBe("ab");
    expect(tramoEntre(escala, 0, escala.cortes.length - 2)).toEqual([null, null]);
  });

  it("el cierre va día a día y junta lo lejano en un «después»", () => {
    const escala = escalaDe("cierre", HOY, FILAS, String);
    const { total, ahora } = repartoDe(FILAS, conValor(SIN_FILTROS, "ccaa", "Cataluña", "solo"), "cierre", escala);
    expect(total.reduce((a, b) => a + b)).toBe(4);
    expect([total[0], total[5], total[12], total.at(-1)]).toEqual([1, 1, 1, 1]);
    expect(ahora.reduce((a, b) => a + b)).toBe(2);
    expect(tramoEntre(escala, 0, 0)).toEqual([null, HOY]);
    expect(tramoEntre(escala, escala.cortes.length - 2, 99)[0]).toBe(HOY + 38);
  });

  it("cuenta aparte lo que no publica el importe", () => {
    const escala = escalaDe("importe", HOY, FILAS, String);
    expect(repartoDe(FILAS, SIN_FILTROS, "importe", escala).sinDato).toBe(1);
  });

  it("el Score empieza en la decena donde hay algo", () => {
    const escala = escalaDe("score", HOY, FILAS, String);
    expect([escala.cortes[0], escala.cortes.at(-1)]).toEqual([40, 101]);
    expect(tramoEntre(escala, 7, escala.cortes.length - 2)).toEqual([75, null]);
  });
});

it("diaNumero rechaza los días que no existen", () => {
  expect(diaNumero("2027-02-31")).toBeNull();
  expect(diaNumero("1970-01-02")).toBe(1);
});
