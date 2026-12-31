import { describe, expect, it } from "vitest";
import type { ChecklistItem, GoNoGoChecklist } from "@/hooks/use-pursuit-checklist";
import { familiasDe, fraseDeEncaje, HUECO_FAMILIA, loQuePide, loTuyo, sitiosDePuentes } from "../encaje";
import { LIENZO } from "../rio-ficha";

const item = (cambios: Partial<ChecklistItem> = {}) =>
  ({
    familia: "certifications",
    requisito: "ISO 27001",
    veredicto: "cumple",
    motivo: "Declarada.",
    evidencia: [{ documento_id: 11, page_number: 4, quote: "ISO 27001", ocr: false }],
    dato_organizacion: "ISO 27001",
    fuente: "pliego",
    ...cambios,
  }) as ChecklistItem;
const familia = (items: ChecklistItem[], sin_hechos = false) => ({
  familia: "certifications",
  etiqueta: "Certificaciones",
  veredicto: "cumple",
  fuente: "pliego",
  sin_hechos,
  items,
});
const contraste = (cambios: object = {}) =>
  ({
    ficha_estado: "extracted",
    requisitos_extraidos: 9,
    cumple: 9,
    no_cumple: 0,
    desconocido_extraidos: 0,
    familias: [],
    ...cambios,
  }) as unknown as GoNoGoChecklist;

describe("familiasDe", () => {
  it("la familia de la que no se sacó nada no pone un puente", () => {
    expect(familiasDe(contraste({ familias: [familia([item()], true), familia([item(), item()])] }))).toEqual([
      expect.objectContaining({
        etiqueta: "Certificaciones",
        requisitos: [
          expect.objectContaining({ clave: "certifications-0" }),
          expect.objectContaining({ clave: "certifications-1" }),
        ],
      }),
    ]);
    expect(familiasDe(undefined)).toEqual([]);
  });

  it("un «cumple» del pliego sin cita queda por comprobar; el de la publicación oficial, no", () => {
    const veredictos = familiasDe(
      contraste({ familias: [familia([item({ evidencia: [] }), item({ evidencia: [], fuente: "placsp" })])] }),
    )[0].requisitos.map(({ veredicto }) => veredicto);
    expect(veredictos).toEqual(["desconocido", "cumple"]);
  });
});

it("lo que concreta el pliego va con su requisito, sin repetir el nombre ni la familia", () => {
  const fila = {
    titulo: "Jefe de proyecto",
    datos: ["Equipo", "Jefe\u00a0de proyecto", "2 personas"],
    citas: [],
    contraste: { familia: "team_requirements" as const, texto: "Jefe de proyecto" },
  };
  const equipo = {
    ...familia([item({ familia: "team_requirements", requisito: "Jefe de proyecto" })]),
    etiqueta: "Equipo requerido",
  };
  const leer = (filas: (typeof fila)[]) => familiasDe(contraste({ familias: [equipo] }), filas)[0].requisitos[0];
  expect(loQuePide(leer([fila]))).toEqual(["2 personas"]);
  // Dos lotes que piden cifras distintas al mismo perfil: ninguna vale para los dos.
  expect(loQuePide(leer([fila, { ...fila, datos: ["5 personas"] }]))).toEqual([]);
});

describe("loTuyo", () => {
  it.each([
    [{}, "Consta en tu organización"],
    [{ requisito: "Jefe de proyecto", dato_organizacion: "Jefe de proyecto: 2 personas" }, "2 personas"],
    [{ requisito: "Jefe de proyecto", dato_organizacion: "Jefe sénior: 1 persona" }, "Jefe sénior: 1 persona"],
    [{ veredicto: "no_cumple", dato_organizacion: null }, "No consta en tu organización"],
    [{ veredicto: "desconocido", dato_organizacion: null }, "Sin declarar"],
    [{ veredicto: "desconocido", dato_organizacion: "Dos contratos" }, "Dos contratos"],
  ] as const)("%o se lee «%s»", (cambios, dicho) => {
    const [{ requisitos }] = familiasDe(contraste({ familias: [familia([item(cambios)])] }));
    expect(loTuyo(requisitos[0])).toBe(dicho);
  });
});

describe("sitiosDePuentes", () => {
  it("sin requisitos no hay puentes; con uno, va en el centro", () => {
    expect(sitiosDePuentes([])).toEqual([]);
    expect(sitiosDePuentes([1])).toEqual([[LIENZO.ancho / 2]]);
  });

  it("hasta nueve, todos a la misma distancia, sean de la familia que sean", () => {
    const sitios = sitiosDePuentes([2, 5, 1, 1]).flat();
    const paso = LIENZO.ancho / 9;
    sitios.forEach((x, i) => expect(x).toBeCloseTo(paso * (i + 0.5)));
  });

  it("con más, cada familia guarda sitio para su rótulo y ningún puente se sale ni se cruza", () => {
    const porFamilia = sitiosDePuentes([1, 22, 1, 1]);
    const sitios = porFamilia.flat();
    expect(sitios).toHaveLength(25);
    expect(sitios).toEqual(sitios.toSorted((a, b) => a - b));
    expect(sitios[0]).toBeGreaterThanOrEqual(HUECO_FAMILIA / 2);
    expect(sitios[24]).toBeLessThanOrEqual(LIENZO.ancho - HUECO_FAMILIA / 2);
    // Las dos últimas, de un solo puente, caben una al lado de la otra.
    expect(sitios[24] - sitios[23]).toBeGreaterThanOrEqual(HUECO_FAMILIA);
  });
});

describe("fraseDeEncaje", () => {
  const dicha = (cambios: object, leyendo = false) => {
    const { primera, segunda, espera } = fraseDeEncaje(contraste(cambios), leyendo);
    return [primera, segunda, espera];
  };

  it("dice lo que se cumple y lo que lo impide", () => {
    expect(dicha({ cumple: 6, no_cumple: 2, desconocido_extraidos: 1 })).toEqual([
      "Cumples 6 de 9.",
      "2 no se cumplen y queda 1 duda.",
      true,
    ]);
    expect(dicha({ cumple: 8, no_cumple: 1 })[1]).toBe("Uno no se cumple.");
    expect(dicha({ cumple: 7, desconocido_extraidos: 2 })[1]).toBe("Quedan 2 dudas.");
  });

  it("el pleno solo se afirma con todo leído", () => {
    expect(dicha({})).toEqual(["Cumples 9 de 9.", "Nada te frena.", false]);
    expect(dicha({ familias: [familia([], true)] })[1]).toBe("Nada de lo leído te frena.");
    expect(dicha({ ficha_estado: null })).toEqual(["Cumples 9 de 9.", "Falta leer el pliego.", true]);
  });

  it("sin requisitos dice si falta leer, si se está leyendo o si no los hay", () => {
    const nada = { requisitos_extraidos: 0, cumple: 0 };
    expect(dicha({ ...nada, ficha_estado: null })[0]).toBe("Falta leer el pliego.");
    expect(dicha({ ...nada, ficha_estado: null }, true)[0]).toBe("Leyendo el pliego.");
    expect(dicha(nada)).toEqual(["Nada que comparar.", "El pliego no trae requisitos.", false]);
    expect(fraseDeEncaje(undefined, false).segunda).toBeNull();
  });
});
