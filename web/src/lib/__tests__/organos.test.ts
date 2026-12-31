import { describe, expect, it } from "vitest";

import { hrefBuscarOrgano, hrefFichaCuenta, hrefFichaOrgano, terminoDelCliente } from "../organos";

describe("direcciones de Órganos", () => {
  it("un nombre con barra y con & llega entero a la ficha", () => {
    const organo = "Consejería de Hacienda / Dirección & Compras";
    const url = new URL(hrefFichaOrgano(organo), "https://outvey.test");
    expect(url.pathname).toBe("/organos/ficha");
    expect(url.searchParams.get("organo")).toBe(organo);
  });

  it("la ficha de un cliente va por su cuenta, y la búsqueda abre todos los órganos", () => {
    expect(hrefFichaCuenta(12)).toBe("/organos/ficha?cuenta=12");
    expect(hrefBuscarOrgano("renfe & co")).toBe("/organos?vista=todos&organo_q=renfe%20%26%20co");
  });
});

describe("qué se busca para juntar los órganos de un cliente", () => {
  it.each([
    ["Aeropuertos", "Aena. Dirección de Contratación", "Aeropuertos"],
    ["Aena. Dirección de Contratación", "Aena. Dirección de Contratación", "Aena"],
    [
      "Junta de Gobierno del Ayuntamiento de Madrid",
      "Junta de Gobierno del Ayuntamiento de Madrid",
      "Ayuntamiento de Madrid",
    ],
    ["Dirección Financiera de RENFE-Operadora", "Dirección Financiera de RENFE-Operadora", "RENFE"],
    ["ALCALDÍA DE SORIA", "ALCALDÍA DE SORIA", ""],
    ["Consejo de Administración", "Consejo de Administración", ""],
  ])("%s", (nombre, organo_nombre, esperado) => {
    expect(terminoDelCliente({ nombre, organo_nombre })).toBe(esperado);
  });
});
