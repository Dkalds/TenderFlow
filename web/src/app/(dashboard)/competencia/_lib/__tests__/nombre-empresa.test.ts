import { describe, expect, it } from "vitest";

import { nombreEmpresa, nombresCortos } from "../nombre-empresa";

// Nombres tal como los publica la fuente.
describe("nombreEmpresa", () => {
  it.each([
    ["IBM GLOBAL SERVICES ESPAÑA S.A.", "IBM Global Services España"],
    ["INFORMATICA EL CORTE INGLES, S.A.", "Informática El Corte Inglés"],
    ["ORANGE ESPAGNE, S.A.U.", "Orange Espagne"],
    ["TECHEDGE ESPAÑA, SL", "Techedge España"],
    ["Vodafone España, S.A.U.", "Vodafone España"],
    ["T.Systems ITC Iberia, SAU", "T.Systems ITC Iberia"],
    ["IZERTIS, S.A", "Izertis"],
    ["zertia telecomunicaciones, s.l.", "Zertia Telecomunicaciones"],
    ["Deloitte Technology & Transformation S-L.U.", "Deloitte Technology & Transformation"],
    ["MICROSOFT IBERICA, S.R.L.", "Microsoft Ibérica"],
    ["IT CORPORATE SOLUTIONS SPAIN, S.L.U. (ITCSS)", "IT Corporate Solutions Spain"],
    ["NTT DATA SPAIN, S.L.U. - AVVALE ESPAÑA, S.L.U.", "NTT Data Spain y Avvale España"],
    ["ATECH ADVANCED SOLUTIONS, S.A. - IBERMATICA S.A.", "Atech Advanced Solutions e Ibermática"],
    ["Specialist Computer Centres", "Specialist Computer Centres"],
    ["TSYVALUE", "Tsyvalue"],
  ])("%s → %s", (publicado, leido) => {
    expect(nombreEmpresa(publicado)).toBe(leido);
  });

  it("nunca se queda en blanco", () => {
    expect(nombreEmpresa("S.L.")).toBe("S.L.");
    expect(nombreEmpresa("(sin nombre)")).toBe("(sin nombre)");
  });
});

describe("nombresCortos", () => {
  it("deja la marca", () => {
    const nombres = [
      "TELEFONICA SOLUCIONES DE INFORMATICA Y COMUNICACIONES DE ESPAÑA, S.A.U.",
      "INDRA SOLUCIONES TECNOLOGIAS DE LA INFORMACIÓN, S.L.U.",
      "INFORMATICA EL CORTE INGLES, S.A.",
      "NTT DATA SPAIN, S.L.U. - AVVALE ESPAÑA, S.L.U.",
      "SISTEMAS AVANZADOS DE TECNOLOGÍA, S.A.",
      "IT CORPORATE SOLUTIONS SPAIN, S.L.U.",
      "INFORMATICA I COMUNICACIONS DE TARRAGONA, SA",
      "Grup de Serveis Triangle S.A.",
      "KONICA MINOLTA BUSINESS SOLUTIONS SPAIN, S.A.",
    ];
    expect([...nombresCortos(nombres).values()]).toEqual([
      "Telefónica",
      "Indra",
      "El Corte Inglés",
      "NTT Data y Avvale",
      "Sistemas Avanzados",
      "IT Corporate Solutions Spain",
      "Informática i Comunicacions de Tarragona",
      "Grup de Serveis Triangle",
      "Konica Minolta",
    ]);
  });

  it("no confunde a dos empresas con la misma marca", () => {
    expect([...nombresCortos(["SEIDOR CONSULTING", "SEIDOR SOLUTIONS, SL", "DEUSTO SEIDOR SA"]).values()]).toEqual([
      "Seidor Consulting",
      "Seidor Solutions",
      "Deusto Seidor",
    ]);
  });
});
