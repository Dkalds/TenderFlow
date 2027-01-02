/** Mi perfil › Avisos: la frase, por dónde sale cada aviso y el dibujo de las cuatro semanas. */
import { describe, expect, it } from "vitest";
import type { NotificationPreference, NotificationPreferencesResult } from "@/lib/api-types";
import { respuestaDeContrato } from "@/test/contrato";
import {
  cambiosDeGrupo,
  cambiosDeUmbral,
  cambiosHacia,
  destinoDelResto,
  fraseDeAvisos,
  gruposDe,
  marcasDe,
  rotulosDePlazos,
  salidaDe,
  salidaDeGrupo,
  salidasDe,
  SUPERFICIE_Y,
  superficieDe,
  textoDePausa,
  umbralDe,
  xDeDia,
  type Repaso,
} from "../avisos";

const PREFS = respuestaDeContrato("/api/v1/me/notification-preferences");
const REPASO = respuestaDeContrato("/api/v1/me/notification-preferences/repaso");

const tipo = (nombre: string) => PREFS.tipos!.find((t) => t.tipo === nombre)!;
const con = (...items: Pick<NotificationPreference, "tipo" | "canal" | "frecuencia">[]) =>
  ({ ...PREFS, items: items.map((i) => ({ ...i, organization_id: null })) }) satisfies NotificationPreferencesResult;
const repaso = (cifras: Partial<Repaso>): Repaso => ({
  ...REPASO,
  total: 10,
  al_momento: 0,
  en_resumen: 0,
  solo_en_la_app: 0,
  correos: 0,
  ...cifras,
});

describe("fraseDeAvisos", () => {
  it.each([
    [{ al_momento: 3, en_resumen: 7, correos: 4 }, "3 avisos al momento.", "7 más, en 4 correos."],
    [{ al_momento: 1, en_resumen: 1, correos: 1 }, "1 aviso al momento.", "1 más, en 1 correo."],
    [{ en_resumen: 10, correos: 9 }, "Nada al momento.", "Los 10, en 9 correos."],
    [{ solo_en_la_app: 1 }, "Nada al momento.", "El único, solo en la app."],
    [{ al_momento: 5 }, "5 avisos al momento.", "Y ningún resumen."],
    // Salieron, pero lo tienes todo apagado.
    [{}, "Nada al momento.", "Y ningún resumen."],
    [{ total: 0 }, "Ninguna nueva para ti", "en dos semanas."],
  ])("%o", (cifras, primera, segunda) => {
    expect(fraseDeAvisos(repaso(cifras))).toEqual({ primera, segunda });
  });
});

describe("por dónde sale un aviso", () => {
  it("lee lo fijado y, si nadie lo tocó, el defecto", () => {
    expect(salidaDe(PREFS, tipo("pursuit.assigned"))).toBe("momento");
    expect(salidaDe(PREFS, tipo("pursuit.mention"))).toBe("app");
    expect(salidaDe(PREFS, tipo("informe_semanal"))).toBe("resumen");
  });

  it("solo ofrece lo que ese aviso puede hacer", () => {
    expect(salidasDe(tipo("pursuit.assigned"))).toEqual(["momento", "resumen", "app", "nada"]);
    expect(salidasDe(tipo("informe_semanal"))).toEqual(["resumen", "nada"]);
  });

  it("guarda solo el canal que cambia", () => {
    expect(cambiosHacia(PREFS, tipo("pursuit.assigned"), "momento")).toEqual([]);
    expect(cambiosHacia(PREFS, tipo("pursuit.assigned"), "resumen")).toEqual([
      { tipo: "pursuit.assigned", canal: "email", frecuencia: "daily", organization_id: null },
    ]);
    expect(cambiosHacia(PREFS, tipo("pursuit.assigned"), "nada").map((c) => c.canal)).toEqual(["email", "in_app"]);
  });
});

describe("grupos", () => {
  const [oportunidades, organizacion] = gruposDe(PREFS);

  it("deja fuera los del perfil, que tienen su tarjeta", () => {
    expect(gruposDe(PREFS).map((g) => g.nombre)).toEqual(["Tus oportunidades", "Tu organización"]);
  });

  it("no marca ninguna salida si cada aviso va por su lado", () => {
    expect(salidaDeGrupo(PREFS, oportunidades)).toBeNull();
    const todos = con(
      { tipo: "pursuit.assigned", canal: "email", frecuencia: "daily" },
      { tipo: "pursuit.mention", canal: "email", frecuencia: "daily" },
    );
    expect(salidaDeGrupo(todos, oportunidades)).toBe("resumen");
  });

  it("lleva cada aviso donde puede: sin campana, «En la app» lo apaga", () => {
    expect(cambiosDeGrupo(PREFS, organizacion, "app")).toEqual([
      { tipo: "informe_semanal", canal: "email", frecuencia: "off", organization_id: null },
    ]);
  });
});

describe("lo nuevo que es para ti", () => {
  it("lee el umbral de los dos correos y guarda solo el que cambia", () => {
    expect(umbralDe(PREFS)).toBe("calientes");
    const todas = cambiosDeUmbral(PREFS, "todas");
    expect(todas).toEqual([{ tipo: "perfil.nueva", canal: "email", frecuencia: "immediate", organization_id: null }]);
    expect(umbralDe(con(...todas))).toBe("todas");
    expect(umbralDe(con(...cambiosDeUmbral(PREFS, "ninguna")))).toBe("ninguna");
  });

  it("sin ninguna de las tres cuando un correo está apagado", () => {
    const umbral = umbralDe(con({ tipo: "perfil.nueva", canal: "email", frecuencia: "off" }));
    expect(umbral).toBeNull();
    expect(destinoDelResto(umbral, true)).toMatch(/Has apagado/);
  });

  it("no promete un resumen que no sale", () => {
    expect(destinoDelResto("calientes", true)).toBe("El resto te espera en el resumen por correo.");
    expect(destinoDelResto("ninguna", false)).toBe("Todas te esperan solo en la app: no has elegido días de resumen.");
  });
});

describe("el dibujo", () => {
  it("pone encima lo que interrumpe, debajo lo que espera, y cada uno en su día", () => {
    const [momento, espera, otra, plazo] = marcasDe(REPASO);
    expect(momento).toMatchObject({ clase: "momento", x: xDeDia(-1) });
    // El dibujo dice el día con su sitio; la lista que lo sustituye, con palabras.
    expect(momento.texto).toBe("Ayuntamiento de Bilbao, 87 puntos, el 30 de diciembre");
    expect(momento.y).toBeLessThan(SUPERFICIE_Y);
    expect(espera.y).toBeGreaterThan(SUPERFICIE_Y);
    expect(otra.y).toBeGreaterThan(espera.y);
    // Sin órgano publicado, el título.
    expect(otra.texto).toMatch(/^Migración del portal, 58 puntos/);
    expect(plazo).toMatchObject({ clase: "plazo", x: xDeDia(8) });
  });

  it("aprieta un día con muchos para que ninguno se salga", () => {
    const [aviso] = REPASO.avisos!;
    const marcas = marcasDe({ ...REPASO, plazos: [], avisos: Array.from({ length: 40 }, () => aviso) });
    expect(Math.min(...marcas.map((m) => m.y))).toBeGreaterThan(0);
  });

  it("dice a quién le llega un plazo que cae en la pausa", () => {
    expect(rotulosDePlazos(REPASO, 14, "Marta")[0].detalle).toContain("Marta");
    expect(rotulosDePlazos(REPASO, 0, "Marta")[0].detalle).not.toContain("Marta");
    expect(marcasDe(REPASO, 14, "Marta").at(-1)?.texto).toMatch(/plazo el 8 de enero, para Marta$/);
    expect(marcasDe(REPASO, 0, "Marta").at(-1)?.texto).not.toContain("Marta");
  });

  it("la superficie se queda quieta mientras dura la pausa", () => {
    const alturas = (d: string) =>
      d
        .slice(1)
        .split("L")
        .map((p) => p.split(" ").map(Number));
    const enPausa = alturas(superficieDe(REPASO, 7)).filter(([x]) => x > xDeDia(1) && x < xDeDia(6));
    expect(new Set(enPausa.map(([, y]) => y))).toEqual(new Set([SUPERFICIE_Y]));
  });
});

it("la pausa dice cuándo vuelven", () => {
  expect(textoDePausa("2026-12-31", null)).toMatch(/Vuelven solos/);
  expect(textoDePausa("2026-12-31", "2027-01-01")).toMatch(/vuelven mañana/);
  expect(textoDePausa("2026-12-31", "2027-01-07")).toMatch(/vuelven el 7 de enero/);
});
