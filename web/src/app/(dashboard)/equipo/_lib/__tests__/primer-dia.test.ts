import { describe, expect, it } from "vitest";
import type { Schemas } from "@/lib/api-types";
import { comoQueda, loGanado, nifLimpio, torresDe } from "../primer-dia";

it.each([
  [" b-12.345.674 ", "B12345674"],
  ["ESB12345674", "B12345674"],
  ["B12345675", null],
  ["B1234567", null],
  ["", null],
])("el NIF «%s» se busca como %s", (escrito, limpio) => {
  expect(nifLimpio(escrito)).toBe(limpio);
});

it.each([
  [0, "Todavía sin contratos ganados."],
  [1, "Has ganado 1 contrato: 2 M €."],
  [1200, "Has ganado 1200 contratos: 2 M €."],
])("con %i contratos dice «%s»", (contratos, frase) => {
  expect(loGanado(contratos, "2 M €").replace(".200", "200")).toBe(frase);
});

it.each([
  [{ entran: [], invitados: [] }, "Invita a alguien cuando quieras."],
  [{ entran: ["a@x.es"], invitados: [] }, "Ya sois 2."],
  [{ entran: ["a@x.es"], invitados: ["b@x.es"] }, "Falta que acepte 1 persona."],
  [{ entran: [], invitados: ["b@x.es", "c@x.es"] }, "Falta que acepten 2 personas."],
])("al acabar con %o dice «%s»", (resultado, frase) => {
  expect(comoQueda(resultado)).toBe(frase);
});

describe("una torre por tecnología", () => {
  const de = (...tecnologias: (string | null)[]) =>
    torresDe(tecnologias.map((tecnologia) => ({ tecnologia }) as Schemas["CompetitiveCompanyAwardDTO"]));

  it("un contrato de dos tecnologías cuenta en las dos, y uno sin ninguna, en ninguna", () => {
    expect(de("SAP,ORACLE", "SAP", null, "SAP, SAP")).toEqual([
      { tecnologia: "SAP", contratos: 3 },
      { tecnologia: "ORACLE", contratos: 1 },
    ]);
  });

  it("van de más a menos, sin dejarse ninguna", () => {
    const orden = de("A", "B", "C", "D", "E", "F", "F").map(({ tecnologia }) => tecnologia);
    expect(orden).toEqual(["F", "A", "B", "C", "D", "E"]);
  });
});
