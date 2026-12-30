import { afterEach, expect, it, vi } from "vitest";

/** `CONTACT_EMAIL` se resuelve en el import: cada caso necesita su módulo recién evaluado. */
function importarContacto(email?: string) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_CONTACT_EMAIL", email);
  return import("../contacto");
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

it.each([
  ["sin definir", undefined, null],
  ["en blanco", "   ", null],
  ["con espacios de más", "  acceso@tenderflow.example  ", "acceso@tenderflow.example"],
])("con la variable %s, CONTACT_EMAIL es %s, y el CTA va siempre al formulario de la portada", async (...caso) => {
  const [, valor, email] = caso;
  const { CONTACT_EMAIL, ANCLA_SOLICITUD, solicitarAccesoHref } = await importarContacto(valor);

  expect(CONTACT_EMAIL).toBe(email);
  // Con `/#` sirve también desde otra ruta, como /login.
  expect(solicitarAccesoHref()).toBe("/#solicitar-acceso");
  expect(ANCLA_SOLICITUD).toBe("solicitar-acceso");
});
