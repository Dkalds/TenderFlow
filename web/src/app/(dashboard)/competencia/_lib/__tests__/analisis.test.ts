import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api-types";

import { vencimiento } from "../../__tests__/competidores-fixtures";
import { TOPE_VENCIMIENTOS } from "../../_hooks/use-vencimientos";
import {
  añosSeguidos,
  escalaAnual,
  fraseOfertas,
  notasDeAntes,
  opcionesDePeriodo,
  periodoDe,
  periodoInicial,
  titularContraMi,
  titularDe,
  titularIdentidad,
  tituloAnual,
  tituloComunidades,
  tituloContratos,
  tituloCortes,
  tituloVencimientos,
} from "../analisis";

const HOY = "2026-12-29";
const SIN_FECHAS = { desde: null, hasta: null };
const plano = (texto: string | null) => texto?.replace(/\u00a0/g, " ");

describe("el periodo", () => {
  it("abre con todos los años, o con las fechas del ámbito si las hay", () => {
    expect(periodoInicial(false)).toBe("todo");
    expect(periodoInicial(true)).toBe("ambito");
  });

  it("solo ofrece las fechas del ámbito y salir de él cuando los hay", () => {
    const valores = (conFechas: boolean, conFiltros: boolean) =>
      opcionesDePeriodo({ conFechas, conFiltros }, HOY).map((o) => o.value);
    expect(valores(false, false)).toEqual(["12m", "2026", "2025", "2024", "3y", "todo"]);
    expect(valores(true, true)).toEqual(["ambito", "12m", "2026", "2025", "2024", "3y", "todo", "historico"]);
  });

  it.each([
    ["12m", { fecha_desde: "2025-12-30", fecha_hasta: HOY }, "en los últimos 12 meses"],
    ["2026", { fecha_desde: "2026-01-01", fecha_hasta: HOY }, "en 2026"],
    ["2025", { fecha_desde: "2025-01-01", fecha_hasta: "2025-12-31" }, "en 2025"],
    ["3y", { fecha_desde: "2023-12-30", fecha_hasta: HOY }, "en los últimos tres años"],
    ["todo", {}, null],
    ["historico", {}, null],
  ] as const)("%s pide sus fechas y se llama por su nombre", (clave, params, en) => {
    expect(periodoDe(clave, { rango: SIN_FECHAS, filtrado: false }, HOY)).toMatchObject({ params, en });
  });

  it("las fechas del ámbito pueden tener un solo extremo", () => {
    const rango = { desde: "2026-02-01", hasta: null };
    expect(periodoDe("ambito", { rango, filtrado: false }, HOY).params).toEqual({ fecha_desde: "2026-02-01" });
  });

  it("con filtros, todos los años no es toda su historia; el histórico sí", () => {
    const de = (clave: "todo" | "historico") => periodoDe(clave, { rango: SIN_FECHAS, filtrado: true }, HOY);
    expect(de("todo").en).toBe("con estos filtros");
    expect(de("historico").en).toBeNull();
  });
});

describe("notasDeAntes", () => {
  const comparacion = {
    desde: "2026-01-01",
    hasta: HOY,
    anterior_desde: "2025-01-03",
    anterior_hasta: "2025-12-31",
    contratos: 12,
    contratos_anterior: 15,
    importe: 480_000,
    importe_anterior: 400_000,
  };
  const notas = (clave: Parameters<typeof notasDeAntes>[1], mas: Partial<typeof comparacion> = {}) => {
    const { importe, contratos } = notasDeAntes({ comparacion: { ...comparacion, ...mas } }, clave);
    return [plano(importe), contratos];
  };

  it("cada periodo dice con qué se compara", () => {
    expect(notas("12m")).toEqual(["400 mil € un año antes", "15 un año antes"]);
    expect(notas("3y")).toEqual(["400 mil € en los tres anteriores", "15 en los tres anteriores"]);
    expect(notas("2025", { hasta: "2025-12-31" })[1]).toBe("15 en 2024");
    // Un año empezado se compara con los días que le preceden, no con el año anterior.
    expect(notas("2026")[1]).toBe("15 del 3 ene 2025 al 31 dic 2025");
    expect(notas("todo")).toEqual(["480 mil € en el último año", "12 en el último año"]);
  });

  it("sin nada antes lo dice; en tres años puede faltar historia, y calla", () => {
    expect(notas("12m", { importe_anterior: 0, contratos_anterior: 0 })).toEqual([
      "nada un año antes",
      "ninguno un año antes",
    ]);
    expect(notas("3y", { contratos_anterior: 0 })).toEqual([undefined, null]);
  });
});

describe("titularDe", () => {
  const perfil = (
    totales: Partial<Schemas["CompetitiveCompanyTotalsDTO"]>,
    clientes: Partial<Schemas["CompetitiveCompanyProfileDTO"]["concentracion_clientes"]> = {},
  ) => ({
    totales: {
      contratos: 20,
      importe_total: 1e6,
      comparables: 10,
      cobertura_ofertas_pct: 80,
      familias_cpv: 2,
      territorios: 3,
      organos: 9,
      pct_mayor_contrato: 10,
      pct_dos_mayores_contratos: 18,
      ...totales,
    },
    concentracion_clientes: { top1_contratos_pct: 10, top1_importe_pct: 20, top3_importe_pct: 45, ...clientes },
  });
  const titular = (en: string | null, ...args: Parameters<typeof perfil>) =>
    titularDe(perfil(...args), en, (nombre) => nombre).join(" ");

  it.each([
    ["nada", { contratos: 0 }, {}, "No ha ganado nada en 2026."],
    ["uno", { contratos: 1, pct_mayor_contrato: 100 }, {}, "Ha ganado un solo contrato en 2026."],
    ["dos", { contratos: 2, pct_mayor_contrato: 80 }, {}, "Ha ganado dos contratos en 2026."],
    ["un contrato que pesa", { pct_mayor_contrato: 47 }, {}, "Un contrato es el 47% de lo que ha ganado en 2026."],
    [
      "dos contratos que pesan",
      { pct_mayor_contrato: 30, pct_dos_mayores_contratos: 55 },
      {},
      "Dos contratos son el 55% de lo que ha ganado en 2026.",
    ],
    [
      "un cliente que pesa",
      {},
      { organo_principal: "Aena", top1_importe_pct: 62 },
      "Aena le compra el 62% de lo que ha ganado en 2026.",
    ],
    ["nada que pese", {}, {}, "Vende a 9 organismos: tres suman el 45%."],
    // Con tres organismos, «los tres primeros» son todos.
    ["pocos organismos", { organos: 3 }, {}, "Ha ganado 20 contratos en 2026."],
  ])("con %s", (_, totales, clientes, dice) => {
    expect(titular("en 2026", totales, clientes)).toBe(dice);
  });

  it("sin periodo habla de toda su historia", () => {
    expect(titular(null, { pct_mayor_contrato: 47 })).toBe("Un contrato es el 47% de todo lo que ha ganado.");
    expect(titular(null, { contratos: 1 })).toBe("Ha ganado un solo contrato en toda su historia.");
  });
});

describe("los años", () => {
  const año = (anio: number, importe: number, contratos = 1) => ({ anio, importe, contratos });

  it("rellena los que no vienen, hasta hoy", () => {
    expect(añosSeguidos([año(2026, 5), año(2023, 3)], HOY).map((a) => a.importe)).toEqual([3, 0, 0, 5]);
    expect(añosSeguidos([], HOY)).toEqual([]);
  });

  it("compara años cerrados: el que corre no cuenta", () => {
    const de = (...importes: number[]) =>
      plano(
        tituloAnual(
          importes.map((n, i) => año(2027 - importes.length + i, n)),
          HOY,
        ),
      );
    expect(de(3.3e6, 9e6, 58.3e6, 1)).toBe("En dos años ha pasado de 3,3 M € a 58,3 M €.");
    expect(de(1e6, 2e6, 1)).toBe("En un año ha pasado de 1 M € a 2 M €.");
    expect(de(1e6, 9e6, 1.1e6, 1)).toBe("Gana parecido desde hace dos años.");
    expect(de(1e6, 1.05e6, 1)).toBe("Gana parecido al año anterior.");
    expect(de(0, 2e6, 1)).toBe("Lo que gana cada año");
    expect(de(1e6)).toBe("Lo que gana cada año");
  });

  it("las barras van en la unidad en la que se leen", () => {
    const grande = escalaAnual([año(2025, 58.3e6), año(2026, 20_000)]);
    expect(grande.unidad).toBe("Millones de euros");
    expect([58.3e6, 20_000, 0].map(grande.cifra)).toEqual(["58,3", "<0,1", "0"]);
    const chica = escalaAnual([año(2025, 120_500)]);
    expect([chica.unidad, chica.cifra(120_500)]).toEqual(["Miles de euros", "120,5"]);
  });
});

it("tituloComunidades distingue dónde gana más dinero de dónde gana más veces", () => {
  const parte = (label: string, importe: number, contratos: number, cuota_empresa_pct = 40) => ({
    label,
    importe,
    contratos,
    cuota_empresa_pct,
  });
  expect(tituloComunidades([])).toBe("Dónde gana");
  expect(tituloComunidades([parte("País Vasco", 9, 3)])).toBe("Solo gana en el País Vasco.");
  expect(tituloComunidades([parte("Comunidad Valenciana", 9, 3), parte("Madrid", 5, 8)])).toBe(
    "Gana más dinero en la Comunidad Valenciana y más contratos en Madrid.",
  );
  expect(tituloComunidades([parte("Madrid", 9, 8), parte("Galicia", 5, 3)])).toBe(
    "Donde más gana es en Madrid: el 40%.",
  );
});

it("tituloCortes compara solo las celdas que publican su baja, y si se distinguen", () => {
  const corte = (clave: string, baja_media: number | null) => ({ clave, baja_media, n: 9, importe_total: 1 });
  expect(tituloCortes([corte("Abierto", 0.15), corte("Restringido", null), corte("Negociado", 0.04)])).toBe(
    "Baja un 15% en «Abierto» y un 4% en «Negociado».",
  );
  expect(tituloCortes([corte("Abierto", 0.15), corte("Negociado", 0.14)])).toBe("Cómo gana según el concurso");
  expect(tituloCortes([corte("Abierto", 0.15)])).toBe("Cómo gana según el concurso");
});

it("tituloVencimientos suma lo que se le acaba, salvo que pueda haber más", () => {
  const n = (cuantos: number) => Array.from({ length: cuantos }, (_, i) => vencimiento({ licitacion_id: `L${i}` }));
  expect(tituloVencimientos([])).toBe("No se le acaba nada en 12 meses");
  expect(plano(tituloVencimientos(n(1)))).toBe("En 12 meses se le acaba un contrato: 500 mil €.");
  expect(plano(tituloVencimientos(n(3)))).toBe("En 12 meses se le acaban 3 contratos: 1,5 M €.");
  expect(tituloVencimientos(n(TOPE_VENCIMIENTOS))).toBe("En 12 meses se le acaban al menos 50 contratos.");
  // El importe de un acuerdo marco es el de todos los que entran en él.
  const marco = { ...n(1)[0], sistema_contratacion: "marco" as const, importe_adjudicado: 90e6 };
  expect(plano(tituloVencimientos([marco, ...n(3)]))).toBe(
    "En 12 meses se le acaban 3 contratos: 1,5 M €, y 1 acuerdo marco.",
  );
  expect(tituloVencimientos([marco])).toBe("En 12 meses solo se le acaban acuerdos marco.");
  // Uno con 50 lotes llena el tope y puede dejar fuera contratos suyos.
  const lotes = Array.from({ length: TOPE_VENCIMIENTOS }, () => marco);
  expect(tituloVencimientos(lotes)).toBe("En 12 meses sobre todo se le acaban acuerdos marco.");
  expect(tituloVencimientos([...lotes, ...n(1)])).toBe(
    "En 12 meses se le acaba al menos un contrato, y 1 acuerdo marco.",
  );
  // El que no publica su importe se cuenta, y la suma deja de ser la de todos.
  const sinImporte = { ...n(1)[0], importe_adjudicado: null };
  expect(tituloVencimientos([sinImporte, sinImporte])).toBe("En 12 meses se le acaban 2 contratos.");
  expect(plano(tituloVencimientos([...n(1), sinImporte]))).toBe(
    "En 12 meses se le acaban 2 contratos: al menos 500 mil €.",
  );
});

it("los contratos y las ofertas concuerdan en número", () => {
  expect(tituloContratos(17, "de 2026")).toBe("Sus 17 contratos de 2026");
  expect(tituloContratos(1, "")).toBe("Su único contrato");
  expect([null, 0, 1, 4].map(fraseOfertas)).toEqual([
    "no consta cuántas ofertas hubo",
    "no consta cuántas ofertas hubo",
    "fue la única oferta",
    "ganó entre 4 ofertas",
  ]);
});

it("titularIdentidad dice si son varios nombres, varias fichas o una", () => {
  expect(titularIdentidad(3, 2).join(" ")).toBe("Firma con 3 nombres. Aquí es una sola empresa.");
  expect(titularIdentidad(1, 2).join(" ")).toBe("Está 2 veces en el registro. Aquí es una sola empresa.");
  expect(titularIdentidad(1, 1)).toEqual(["Firma siempre con el mismo nombre.", null]);
});

it("titularContraMi cuenta los cruces y cómo acabaron", () => {
  const con = (...resultados: Schemas["Batalla"]["resultado"][]) =>
    titularContraMi({
      n: resultados.length,
      ventana: "últimos 24 meses",
      batallas: resultados.map((resultado) => ({ resultado }) as Schemas["Batalla"]),
    }).join(" ");
  expect(con()).toBe("No has coincidido con ella en los últimos 24 meses.");
  expect(con("sin_resolver")).toBe("Has coincidido con ella en un concurso. Ninguno está resuelto.");
  expect(con("ganamos", "ellos_ganaron", "ellos_ganaron", "perdimos")).toBe(
    "Has coincidido con ella en 4 concursos. Ganaste uno, ganaron ellos 2, perdiste uno.",
  );
});
