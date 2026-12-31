import { expect, it } from "vitest";
import { idDeLoPegado } from "../expediente-pegado";

it.each([
  ["  placsp:1:EXP/1 ", "placsp:1:EXP/1"],
  ["https://app.test/detalle?lic=placsp%3A1%3AEXP%2F1", "placsp:1:EXP/1"],
  ["https://app.test/competencia?vista=revision&ver=ted%3A2", "ted:2"],
  ["https://app.test/licitaciones/madrid/soporte-sap/cGxhY3Nw", "cGxhY3Nw"],
  ["https://app.test/licitaciones/madrid/soporte-sap/cGxhY3Nw/?utm=x", "cGxhY3Nw"],
])("de «%s» saca el identificador", (pegado, id) => {
  expect(idDeLoPegado(pegado)).toBe(id);
});
