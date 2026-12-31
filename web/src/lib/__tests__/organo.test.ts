/** El nombre corto de un órgano y cómo se encaja en una frase. */
import { describe, expect, it } from "vitest";
import { deOrgano, nombreCortoOrgano } from "@/lib/organo";

describe("nombreCortoOrgano", () => {
  it.each([
    // El cargo o el órgano que firma, también encadenados y en gallego.
    ["Alcaldía del Ayuntamiento de Vigo", "Ayuntamiento de Vigo"],
    ["Junta de Gobierno Local del Ayuntamiento de Getafe", "Ayuntamiento de Getafe"],
    ["Xunta de Goberno do Concello de Lugo", "Concello de Lugo"],
    ["Rectorado de la Universidad de León", "Universidad de León"],
    [
      "Presidencia del Consejo de Administración de la Empresa Municipal de Transportes de Madrid, S.A.",
      "Empresa Municipal de Transportes de Madrid",
    ],
    // A la vasca, con el cargo detrás.
    ["Ayuntamiento de Tolosa-Alcaldía", "Ayuntamiento de Tolosa"],
    // Las siglas entre paréntesis son como se le conoce.
    ["Presidencia de la Autoridad Portuaria de Barcelona (PORT DE BARCELONA)", "PORT DE BARCELONA"],
    // La dirección sobra delante de una entidad con nombre propio.
    ["Dirección Gerencia del Hospital Universitario La Paz", "Hospital Universitario La Paz"],
    ["Dirección General de ENAIRE", "ENAIRE"],
    // La forma jurídica y la coletilla.
    ["Aguas de Burgos SA", "Aguas de Burgos"],
    ["Canal de Isabel II, S.A.M.P.", "Canal de Isabel II"],
    ["Consejería de Educación, Ciencia y Universidades", "Consejería de Educación"],
    // Los nombres del corpus que se torcían: cargo compuesto, artículo delante, punto y repetido.
    ["Alcaldía-Presidencia del Ayuntamiento de Móstoles", "Ayuntamiento de Móstoles"],
    ["Ayuntamiento de Ermua-Alcalde-Presidente", "Ayuntamiento de Ermua"],
    ["LANTIK-Diputado Foral y Presidente/a", "LANTIK"],
    ["LANTIK - LANTIK", "LANTIK"],
    ["La Mesa del Parlamento de Navarra", "Parlamento de Navarra"],
    ["Aena. Presidencia. Consejero Delegado", "Aena"],
    ["Presidencia Ejecutiva de la Agencia E.F.E. S.A.U., S.M.E.", "Agencia E.F.E."],
    [
      "Junta de Contratación de los Servicios Centrales en el Ministerio de Hacienda",
      "Servicios Centrales en el Ministerio de Hacienda",
    ],
    ["Área de Gobierno de Economía, Innovación y Hacienda del Ayuntamiento de Madrid", "Ayuntamiento de Madrid"],
    ["Teniente de Alcalde de Contratación del Ayuntamiento de Antequera", "Ayuntamiento de Antequera"],
    ["Consejo de Administración de Medio Ambiente, Agua, Residuos y Energía de Cantabria, S.A.(MARE S.A.)", "MARE"],
    [
      "Delegada de la Empresa Provincial de Informática de Cádiz S.A. - EPICSA",
      "Empresa Provincial de Informática de Cádiz",
    ],
    ["Gerencia de Fraternidad Muprespa - Mútua Colaboradora con la Seguridad Social nº 275", "Fraternidad Muprespa"],
  ])("«%s» es «%s»", (oficial, corto) => {
    expect(nombreCortoOrgano(oficial)).toBe(corto);
  });

  it.each([
    "Junta de Andalucía",
    "Dirección General de Tributos",
    "Secretaría General de Instituciones Penitenciarias",
    "Ayuntamiento de Vitoria-Gasteiz",
    "Consorcio de Aguas (en liquidación)",
    // La provincia o la materia entre paréntesis no son unas siglas.
    "Ayuntamiento de Arganda (MADRID)",
    "Subdirección General de Contratación de Tecnologías (TIC)",
    "Centro Nacional de Investigaciones Cardiovasculares (F.S.P.)",
    "SEPE",
  ])("«%s» se queda como está", (organo) => {
    expect(nombreCortoOrgano(organo)).toBe(organo);
  });

  it("si al quitar no queda nada, vuelve el nombre entero", () => {
    expect(nombreCortoOrgano(", S.A.")).toBe(", S.A.");
  });
});

describe("deOrgano", () => {
  it.each([
    ["Ayuntamiento de Vigo", "del Ayuntamiento de Vigo"],
    ["Instituto Nacional de Estadística", "del Instituto Nacional de Estadística"],
    ["Universidad de León", "de la Universidad de León"],
    ["Junta de Andalucía", "de la Junta de Andalucía"],
    ["Tribunal de Cuentas", "del Tribunal de Cuentas"],
    ["Àrea Metropolitana de Barcelona", "del Àrea Metropolitana de Barcelona"],
    ["Confederación Hidrográfica del Ebro", "de la Confederación Hidrográfica del Ebro"],
    ["Diputació de Barcelona", "de la Diputació de Barcelona"],
    ["Director General de Telecomunicaciones", "del Director General de Telecomunicaciones"],
    ["Directora General de Medio Ambiente", "de la Directora General de Medio Ambiente"],
    ["ENAIRE", "de ENAIRE"],
    ["Aguas de Burgos", "de Aguas de Burgos"],
  ])("«%s» en una frase es «%s»", (corto, enFrase) => {
    expect(deOrgano(corto)).toBe(enFrase);
  });
});
