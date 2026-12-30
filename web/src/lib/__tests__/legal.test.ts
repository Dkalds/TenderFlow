import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * Qué identidad publica el aviso legal. Los predicados se prueban sueltos en
 * `legal-placeholder.test.ts`; aquí, que `legal.ts` los aplica a las variables.
 *
 * Las constantes se resuelven en el import: cada caso evalúa el módulo de nuevo.
 */
const ENTORNO_ORIGINAL = { ...process.env };

async function importarLegal(env: { responsable?: string; nif?: string; domicilio?: string }) {
  vi.resetModules();
  delete process.env.NEXT_PUBLIC_LEGAL_RESPONSABLE;
  delete process.env.NEXT_PUBLIC_LEGAL_NIF;
  delete process.env.NEXT_PUBLIC_LEGAL_DOMICILIO;
  if (env.responsable) process.env.NEXT_PUBLIC_LEGAL_RESPONSABLE = env.responsable;
  if (env.nif) process.env.NEXT_PUBLIC_LEGAL_NIF = env.nif;
  if (env.domicilio) process.env.NEXT_PUBLIC_LEGAL_DOMICILIO = env.domicilio;
  return import("../legal");
}

afterEach(() => {
  process.env = { ...ENTORNO_ORIGINAL };
  vi.resetModules();
});

describe("identificación del responsable", () => {
  it.each([
    ["sin variables", {}],
    [
      "con los rellenos que llegaron a producción",
      {
        responsable: "PLACEHOLDER LOCAL - NO DESPLEGAR",
        nif: "X0000000X",
        domicilio: "Domicilio de desarrollo, sin validez legal",
      },
    ],
  ])("%s no publica nada y declara las tres lagunas", async (_caso, env) => {
    const legal = await importarLegal(env);

    expect([legal.LEGAL_RESPONSABLE, legal.LEGAL_NIF, legal.LEGAL_DOMICILIO]).toEqual([null, null, null]);
    expect(legal.identificacionCompleta()).toBe(false);
    expect(legal.lagunasLegales()).toEqual([
      "identificación del responsable del tratamiento",
      "NIF del responsable",
      "domicilio social",
    ]);
  });

  it("un NIF con el control equivocado no se publica, y es la única laguna", async () => {
    const legal = await importarLegal({
      responsable: "Tenderflow Analytics, S.L.",
      nif: "B12345675",
      domicilio: "Paseo de la Castellana 100, 28046 Madrid",
    });

    expect(legal.LEGAL_NIF).toBeNull();
    expect(legal.identificacionCompleta()).toBe(false);
    expect(legal.lagunasLegales()).toEqual(["NIF del responsable"]);
  });

  it("con los tres datos válidos los publica recortados y no falta nada", async () => {
    const legal = await importarLegal({
      responsable: "  Tenderflow Analytics, S.L. ",
      nif: " B12345674 ",
      domicilio: " Paseo de la Castellana 100, 28046 Madrid ",
    });

    expect(legal.LEGAL_RESPONSABLE).toBe("Tenderflow Analytics, S.L.");
    expect(legal.LEGAL_NIF).toBe("B12345674");
    expect(legal.LEGAL_DOMICILIO).toBe("Paseo de la Castellana 100, 28046 Madrid");
    expect(legal.identificacionCompleta()).toBe(true);
    expect(legal.lagunasLegales()).toEqual([]);
  });
});
