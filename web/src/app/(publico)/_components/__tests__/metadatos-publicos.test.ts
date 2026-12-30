import { describe, expect, it, vi } from "vitest";

import { obtenerHubs } from "@/lib/publico-api";
import { OG_IMAGE_COMPARTIDA, TWITTER_COMPARTIDO } from "@/lib/site";
import { metadatosHubCpv } from "../hub-cpv";
import { metadatosPublicos, tituloParaMetadatos } from "../metadatos-publicos";

vi.mock("@/lib/publico-api", () => ({ obtenerHubs: vi.fn(), listarLicitaciones: vi.fn() }));

describe("metadatosPublicos", () => {
  // La página interna comparte su URL con ?p=, no la de la página 1.
  it.each(["/metodologia", "/cpv/72?p=3"])("canonical y og:url salen de la misma ruta: %s", (ruta) => {
    const textos = { title: "Metodología", description: "Cómo se calcula." };
    expect(metadatosPublicos({ titulo: textos.title, descripcion: textos.description, ruta })).toEqual({
      ...textos,
      alternates: { canonical: ruta },
      openGraph: { ...OG_IMAGE_COMPARTIDA, ...textos, url: ruta },
      twitter: { ...TWITTER_COMPARTIDO, ...textos },
    });
  });
});

describe("metadatosHubCpv", () => {
  it.each([
    ["nombra el código si el índice trae su nombre", "72222300", "Servicios de TI", "— Servicios de TI. Objeto"],
    ["si no, la división", "72222300", null, "— servicios de tecnologías de la información. Objeto"],
    ["la omite entera si no cabe", "39000000", null, "CPV 39000000: objeto"],
  ])("%s", async (_caso, codigo, nombre, fragmento) => {
    vi.mocked(obtenerHubs).mockResolvedValue({ ccaa: [], cpv: [{ codigo, nombre, total: 3 }], organo: [] });
    const descripcion = (await metadatosHubCpv(codigo, 1)).description ?? "";
    expect(descripcion).toContain(fragmento);
    expect(descripcion).toMatch(/plazos\.$/);
    expect(descripcion.length).toBeLessThanOrEqual(160);
  });
});

describe("tituloParaMetadatos", () => {
  it.each([
    ["un título que cabe queda intacto", "Servicios de redes", undefined, "Servicios de redes"],
    ["normaliza los espacios de la fuente", "  Servicios   de\nredes  ", undefined, "Servicios de redes"],
    // El carácter siguiente al hueco disponible es un espacio: la palabra cabe entera.
    ["no parte la palabra que coincide con el corte", "uno dos tres cuatro", 13, "uno dos tres…"],
    ["no deja una coma colgando", "Suministro de equipos, licencias y soporte", 24, "Suministro de equipos…"],
    ["no deja un guion colgando", "Lote 1 - Servicios de soporte técnico", 10, "Lote 1…"],
    ["una primera palabra que no cabe se corta a mitad", "Supercalifragilístico expialidoso", 10, "Supercali…"],
    ["sin partir un par sustituto", "abcdefgh😀ij", 10, "abcdefgh…"],
  ])("%s", (_caso, titulo, maximo, esperado) => {
    expect(tituloParaMetadatos(titulo, maximo)).toBe(esperado);
  });

  it("corta entre palabras, con una sola elipsis y sin pasar del máximo, y es idempotente", () => {
    const corto = tituloParaMetadatos(
      "Contratación del servicio de mantenimiento evolutivo y correctivo de la plataforma de administración electrónica",
    );
    expect(corto).toBe("Contratación del servicio de mantenimiento evolutivo y…");
    expect(corto.length).toBeLessThanOrEqual(58);
    expect(tituloParaMetadatos(corto)).toBe(corto);
  });
});
