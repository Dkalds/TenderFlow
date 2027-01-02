import { describe, expect, it } from "vitest";
import { DEL_CCN, propuesta } from "../../__tests__/propuesta";
import { loConfirmado, type Marcas, marcasDe, reconocidaPor, textoAlerta } from "../confirmar";

const NIF = "B12345674"; // pragma: allowlist secret
const NADA: Marcas = {
  tecnologias: [],
  comunidades: false,
  importe: false,
  referencias: false,
  certificaciones: [],
  domicilio: false,
  pyme: false,
};

describe("lo que llega marcado", () => {
  it("todo menos las comunidades y el importe", () => {
    expect(marcasDe(propuesta(DEL_CCN))).toEqual({
      tecnologias: ["SAP", "ORACLE"],
      comunidades: false,
      importe: false,
      referencias: true,
      certificaciones: ["ENS, categoría media"],
      domicilio: true,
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
    expect(loConfirmado(NIF, "Acme", propuesta(DEL_CCN), NADA)).toEqual({
      nif: NIF,
      razon_social: "ACME SERVICIOS SL",
      tecnologias: [],
      referencias: [],
    });
  });

  it("las comunidades son las del perfil propuesto, no todas", () => {
    const todo = { ...NADA, tecnologias: ["SAP"], comunidades: true, importe: true, referencias: true, pyme: true };
    expect(loConfirmado(NIF, "Acme", propuesta(DEL_CCN), todo)).toEqual({
      nif: NIF,
      razon_social: "ACME SERVICIOS SL",
      tecnologias: ["SAP"],
      ccaas: ["Madrid"],
      importe_min: 40_000,
      referencias: propuesta().referencias,
      datos_licitador: { pyme: true },
    });
  });

  it("de dos certificados, el que quedó marcado; y el domicilio, sin decir nada de si es pyme", () => {
    const [media] = DEL_CCN.certificaciones;
    const de = propuesta({ ...DEL_CCN, certificaciones: [{ ...media, nombre: "ENS, categoría alta" }, media] });
    const marcas = { ...NADA, certificaciones: [media.nombre], domicilio: true };
    expect(loConfirmado(NIF, "Acme", de, marcas)).toMatchObject({
      certificaciones: [media],
      datos_licitador: { domicilio: DEL_CCN.domicilio },
    });
    expect(loConfirmado(NIF, "Acme", de, marcas).datos_licitador).not.toHaveProperty("pyme");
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
  ["contratos", NIF, propuesta(DEL_CCN)],
  ["ccn", NIF, propuesta({ ...DEL_CCN, contratos: 0 })],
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
