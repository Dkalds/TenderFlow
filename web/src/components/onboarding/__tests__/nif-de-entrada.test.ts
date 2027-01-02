import { expect, it } from "vitest";
import { dejarNif, nifDejado, nifLimpio, olvidarNif } from "../nif-de-entrada";

it.each([
  [" b-12.345.674 ", "B12345674"],
  ["ESB12345674", "B12345674"],
  ["B12345675", null],
  ["B1234567", null],
  ["", null],
])("el NIF «%s» se busca como %s", (escrito, limpio) => {
  expect(nifLimpio(escrito)).toBe(limpio);
});

it("lo que se deja no toca la dirección ni el almacenamiento, y se olvida", () => {
  const nif = "B12345674"; // pragma: allowlist secret
  dejarNif(nif);
  expect(nifDejado()).toBe(nif);
  expect(window.location.href).not.toContain(nif);
  expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toContain(nif);
  olvidarNif();
  expect(nifDejado()).toBeNull();
});
