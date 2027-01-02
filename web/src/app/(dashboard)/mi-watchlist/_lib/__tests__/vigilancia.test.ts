import { beforeEach, describe, expect, it, vi } from "vitest";
import { regla, reglaSoloPalabra } from "../../__tests__/regla";
import { nombreDeRegla } from "../../_hooks/use-watchlist-rules";
import type { ResultadoCombinado } from "../../_hooks/watchlist-matches";
import type { ApiRule } from "../../_hooks/watchlist-rule-types";
import {
  criteriosExtra,
  cuantosCambios,
  deQuienSon,
  fraseDeVigilancia,
  hazDeRegla,
  origenDe,
  porMirar,
  prefillDeRegla,
  puntoDe,
  reglasDelFaro,
  textoDeVigilancia,
  TOPE_HACES,
} from "../vigilancia";

const resultado = (id_externo: string, over: Partial<ResultadoCombinado> = {}) =>
  ({
    id_externo,
    titulo: `Expediente ${id_externo}`,
    organo_contratacion: "Ayuntamiento",
    estado: "PUB",
    fecha_publicacion: "2026-01-31",
    fecha_limite: "2026-02-20",
    importe: 120000,
    reglas: [1],
    ...over,
  }) as ResultadoCombinado;
const ids = (lista: { id_externo: string }[]) => lista.map((r) => r.id_externo);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-02-01T10:00:00Z") });
});

it.each([
  [["adjudicado"], " en lo que sigues"],
  [["pursuit", "pursuit"], " de tu equipo"],
  [["adjudicado", "pursuit"], " en lo que sigues y en tu equipo"],
  [[], " en lo que sigues"],
])("de quién son los cambios %j:%s", (subtipos, dicho) => {
  expect(
    deQuienSon(
      subtipos.map((subtipo) => ({ subtipo })),
      " en lo que sigues",
    ),
  ).toBe(dicho);
});

describe("lo que espera por ti", () => {
  it("es lo de esta semana que no está guardado ni en juego, y lo que antes cierra va delante", () => {
    const lista = [
      resultado("lejos"),
      resultado("cerca", { fecha_limite: "2026-02-05" }),
      resultado("de-antes", { fecha_publicacion: "2026-01-10" }),
      resultado("en-juego"),
      resultado("guardada"),
    ];
    expect(ids(porMirar(lista, new Set(["en-juego"]), new Set(["guardada"])))).toEqual(["cerca", "lejos"]);
  });

  it("lo que llegó tarde y lo apartado que ha vuelto también esperan, una semana", () => {
    const deAntes = { fecha_publicacion: "2026-01-10", primera_extraccion: "2026-01-10T09:00:00Z" };
    const lista = [
      resultado("tarde", { ...deAntes, primera_extraccion: "2026-01-31T09:00:00Z" }),
      resultado("vuelve", { ...deAntes, deVueltaDesde: "2026-01-30T09:00:00Z" }),
      resultado("volvio-hace-tiempo", { ...deAntes, deVueltaDesde: "2026-01-20T09:00:00Z" }),
    ];
    expect(ids(porMirar(lista, new Set(), new Set()))).toEqual(["tarde", "vuelve"]);
  });

  it("va primero en su haz, marcado, y lo demás detrás por plazo", () => {
    const haz = hazDeRegla(regla({ id: 1 }), {
      resultados: [
        resultado("cierra-antes", { fecha_limite: "2026-02-03" }),
        resultado("espera"),
        resultado("de-otra-regla", { reglas: [2] }),
      ],
      nuevas: new Set(["espera"]),
      foco: null,
      elegida: "espera",
    });
    expect(haz.puntos.map(({ id, espera, elegido }) => [id, espera, elegido])).toEqual([
      ["espera", true, true],
      ["cierra-antes", false, false],
    ]);
  });
});

describe("el faro", () => {
  it("la regla en pausa no alumbra y, con una en foco, las demás se atenúan", () => {
    const nada = { resultados: [], nuevas: new Set<string>() };
    const luz = (id: number, active: boolean, foco: number | null) =>
      hazDeRegla(regla({ id, active }), { ...nada, foco }).luz;
    expect([luz(1, true, null), luz(1, true, 1), luz(1, true, 2), luz(1, false, 1)]).toEqual([
      "encendido",
      "encendido",
      "tenue",
      "apagado",
    ]);
  });

  it("si no caben todas quedan las encendidas con más por mirar, en el orden de siempre", () => {
    const reglas = Array.from({ length: TOPE_HACES + 2 }, (_, i) => regla({ id: i + 1, active: i !== 0 }));
    // La última trae algo nuevo; la 1 está en pausa y la 7 no trae nada.
    const delFaro = reglasDelFaro(reglas, [resultado("a", { reglas: [8] })]);
    expect(delFaro.map((r) => r.id)).toEqual([2, 3, 4, 5, 6, 8]);
    expect(reglasDelFaro(reglas.slice(0, TOPE_HACES), [])).toHaveLength(TOPE_HACES);
  });

  it("un punto dice quién convoca, cuándo cierra y cuánto; sin fecha va al fondo", () => {
    expect(puntoDe(resultado("a"))).toMatchObject({ dias: 19, rotulo: "Ayuntamiento" });
    expect(puntoDe(resultado("a")).detalle).toMatch(/^20 feb, 120/);
    expect(puntoDe(resultado("a", { fecha_limite: "2026-02-01T18:00:00Z" })).detalle).toMatch(/^cierra hoy/);
    expect(puntoDe(resultado("a", { fecha_limite: null, importe: null }))).toMatchObject({
      dias: Infinity,
      detalle: "sin fecha límite",
    });
  });
});

describe("lo que dice la banda", () => {
  const delEquipo = (equipo = {}) =>
    regla({ visibility: "organization", equipo: { propia: false, suscrita: false, ...equipo } as ApiRule["equipo"] });

  it("una regla del equipo sin suscribirse no promete avisar", () => {
    expect(textoDeVigilancia([delEquipo()])).toContain("sin avisarte");
    expect(textoDeVigilancia([delEquipo({ propia: true })])).toContain("en la campana");
  });

  it.each([
    [0, "Sin cambios desde el 28 dic."],
    [1, "1 cambio desde el 28 dic."],
    [12, "12 cambios desde el 28 dic."],
  ])("%i cambios llevan su fecha", (n, frase) => {
    expect(cuantosCambios(n, "2026-12-28T09:00:00Z")).toBe(frase);
  });

  it.each([
    [[], null, "Dinos qué vigilar. Nosotros avisamos."],
    [[regla({ active: false })], null, "Nadie vigila ahora. Enciende una regla."],
    [[regla()], 0, "Vigilamos por ti. Nada nuevo por mirar."],
    [[delEquipo()], 1, "Vigila tu equipo. 1 por mirar."],
    [[delEquipo({ suscrita: true })], null, "Vigilamos por ti."],
    [[regla()], 3, "Vigilamos por ti. 3 por mirar."],
    // Sin saberlo todavía no se dice ni que hay ni que no hay.
    [[regla()], null, "Vigilamos por ti."],
  ])("%#", (reglas, esperan, frase) => {
    const { primera, segunda } = fraseDeVigilancia(reglas, esperan);
    expect([primera, segunda].filter(Boolean).join(" ")).toBe(frase);
  });

  it("promete el correo solo si alguna regla encendida lo manda", () => {
    expect(textoDeVigilancia([regla({ email: "a@example.com" })])).toContain("te llega por correo");
    expect(textoDeVigilancia([regla({ email: "a@example.com", active: false }), regla()])).toContain("en la campana");
    expect(textoDeVigilancia([regla({ active: false })])).toContain("ni el resumen diario");
  });
});

describe("los criterios de una regla", () => {
  it("dos reglas que se llaman igual dicen también qué las separa", () => {
    const deCataluna = reglaSoloPalabra({ id: 1, nombre: "SAP", ccaas: ["Cataluna"] });
    const origen = origenDe([deCataluna, reglaSoloPalabra({ id: 2, nombre: "SAP" }), regla({ id: 3, nombre: "Nube" })]);
    expect(origen(resultado("a", { reglas: [1, 2, 3] }))).toBe("SAP (Cataluña), SAP, Nube");
  });

  it("bajo el nombre va lo que el nombre no dice", () => {
    expect(criteriosExtra(regla({ nombre: "SAP en Madrid" }))).toMatch(/^desde 50.*, CPV 72000000$/);
    expect(criteriosExtra(reglaSoloPalabra())).toBe("");
    expect(criteriosExtra(reglaSoloPalabra({ ccaas: ["Cataluna", "Madrid"] }))).toBe("Cataluña, Madrid");
  });

  it("pasan al formulario completo, salvo si alguno es una lista: ahí se perdería", () => {
    expect(JSON.parse(prefillDeRegla(regla())!)).toEqual({
      q: "SAP",
      cpv: "72000000",
      ccaa: "Madrid",
      importe_min: "50000",
    });
    expect(prefillDeRegla(regla({ ccaas: ["Cataluna", "Madrid"] }))).toBeNull();
    expect(prefillDeRegla({})).toBeNull();
  });

  it("la poca competencia da nombre a una regla que solo lleva eso, y si no va como criterio", () => {
    const sola = { max_ofertas_esperadas: 1 };
    expect(nombreDeRegla(sola)).toBe("Hasta 1 oferta esperada");
    expect(criteriosExtra(sola)).toBe("");
    expect(criteriosExtra(reglaSoloPalabra({ max_ofertas_esperadas: 2 }))).toBe("Hasta 2 ofertas esperadas");
    expect(JSON.parse(prefillDeRegla(sola)!)).toEqual({ ofertas_max: "1" });
  });

  it("la segunda convocatoria, igual: da nombre si va sola, y si no va como criterio", () => {
    expect(criteriosExtra({ solo_relanzadas: true })).toBe("");
    expect(criteriosExtra(reglaSoloPalabra({ solo_relanzadas: true }))).toBe("Parece que vuelven a salir");
  });
});
