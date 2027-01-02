import { describe, expect, it } from "vitest";
import { propuesta } from "../../__tests__/propuesta";
import { loConfirmado, marcasDe, reconocidaPor, textoAlerta } from "../confirmar";

const NIF = "B12345674"; // pragma: allowlist secret
const NADA = { tecnologias: [], comunidades: false, importe: false, referencias: false, pyme: false };

describe("lo que llega marcado", () => {
  it("las tecnologías, las referencias y si es pyme; las comunidades y el importe, no", () => {
    expect(marcasDe(propuesta())).toEqual({
      tecnologias: ["SAP", "ORACLE"],
      comunidades: false,
      importe: false,
      referencias: true,
      pyme: true,
    });
  });

  it("nada de lo que no se sabe", () => {
    expect(marcasDe(null)).toEqual(NADA);
    expect(marcasDe(propuesta({ tecnologias: [], referencias: [], es_pyme: null }))).toEqual(NADA);
  });
});

describe("lo que se guarda", () => {
  it("solo lo marcado", () => {
    expect(loConfirmado(NIF, "Acme", propuesta(), NADA)).toEqual({
      nif: NIF,
      razon_social: "ACME SERVICIOS SL",
      tecnologias: [],
      referencias: [],
    });
  });

  it("las comunidades son las del perfil propuesto, no todas", () => {
    const todo = { tecnologias: ["SAP"], comunidades: true, importe: true, referencias: true, pyme: true };
    expect(loConfirmado(NIF, "Acme", propuesta(), todo)).toEqual({
      nif: NIF,
      razon_social: "ACME SERVICIOS SL",
      tecnologias: ["SAP"],
      ccaas: ["Madrid"],
      importe_min: 40_000,
      referencias: propuesta().referencias,
      datos_licitador: { pyme: true },
    });
  });

  it("que no es pyme también se declara", () => {
    const marcas = { ...NADA, pyme: true };
    expect(loConfirmado(NIF, "Acme", propuesta({ es_pyme: false }), marcas).datos_licitador).toEqual({ pyme: false });
  });

  it("sin reconocerla, el nombre escrito y lo que vende", () => {
    expect(loConfirmado(NIF, "Acme", null, { ...NADA, tecnologias: ["SAP"] })).toEqual({
      nif: NIF,
      razon_social: "Acme",
      tecnologias: ["SAP"],
      referencias: [],
    });
  });
});

it.each([
  ["contratos", NIF, propuesta()],
  // Del maestro solo sale el nombre: no se ha recuperado nada más.
  ["nada", NIF, propuesta({ contratos: 0 })],
  ["nada", NIF, null],
  ["sin_nif", null, null],
] as const)("se cuenta como reconocida por «%s»", (reconocida, nif, de) => {
  expect(reconocidaPor(nif, de)).toBe(reconocida);
});

it.each([
  [0, null],
  [1, "Cada mañana, un correo con lo nuevo de esto."],
  [5, "Cada mañana, un correo con lo nuevo de esto."],
  [6, "Cada mañana, un correo con lo nuevo de las cinco primeras."],
])("con %i tecnologías el correo se anuncia por lo que va a salir", (tecnologias, texto) => {
  expect(textoAlerta(tecnologias)).toBe(texto);
});
