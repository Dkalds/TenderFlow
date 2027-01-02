import { expect, it } from "vitest";
import { comoQueda, loGanado, nifLimpio } from "../primer-dia";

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
  // También si ha ganado otros: que no los veamos de tecnología no es que no haya ganado nada.
  [0, 0, "No vemos contratos tuyos de tecnología."],
  [1, 2e6, "Has ganado 1 contrato de tecnología: 2 M €."],
  [1200, 2e6, "Has ganado 1200 contratos de tecnología: 2 M €."],
  // Ninguno publicó su importe.
  [3, 0, "Has ganado 3 contratos de tecnología."],
])("con %i contratos por %d € dice «%s»", (contratos, importe, frase) => {
  expect(loGanado(contratos, importe).replace(".200", "200").replace(/\s/g, " ")).toBe(frase);
});

it.each([
  [{ entran: [], invitados: [] }, "Invita a alguien cuando quieras."],
  [{ entran: ["a@x.es"], invitados: [] }, "Ya sois 2."],
  [{ entran: ["a@x.es"], invitados: ["b@x.es"] }, "Falta que acepte 1 persona."],
  [{ entran: [], invitados: ["b@x.es", "c@x.es"] }, "Falta que acepten 2 personas."],
])("al acabar con %o dice «%s»", (resultado, frase) => {
  expect(comoQueda(resultado)).toBe(frase);
});
