import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import type { LicitacionPublica } from "@/lib/publico-api";

/**
 * La ficha es la página con más tráfico orgánico de todo el producto, y la que
 * más caro paga cada mentira: quien la lee está decidiendo si prepara una
 * oferta. Estos tests fijan las tres cosas que la ficha hacía mal —publicar el
 * código crudo del estado, presentar un plazo vencido como si siguiera abierto,
 * y ofrecer como única salida un /login donde el alta está apagada— sin entrar
 * en su maquetación, que puede cambiar sin que nada de esto deje de ser cierto.
 */
vi.mock("@/lib/publico-api", () => ({ obtenerLicitacion: vi.fn() }));
vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));

const { obtenerLicitacion } = await import("@/lib/publico-api");
const ficha = await import("../page");
const { default: FichaLicitacion } = ficha;

function anuncio(extra: Partial<LicitacionPublica> = {}): LicitacionPublica {
  return {
    ref: "abc123",
    titulo: "Servicios de mantenimiento de redes",
    expediente: "EXP/2026/1",
    fuente: "placsp",
    ccaa: "Cataluña",
    ...extra,
  };
}

async function pintar(lic: LicitacionPublica) {
  vi.mocked(obtenerLicitacion).mockResolvedValue(lic);
  render(await FichaLicitacion({ params: Promise.resolve({ ccaa: "cataluna", slug: "redes", ref: lic.ref }) }));
}

describe("FichaLicitacion", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-28T10:00:00+02:00"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("traduce el estado en vez de publicar el código de la fuente", async () => {
    await pintar(anuncio({ estado: "AGR", fecha_limite: "2026-03-03" }));

    expect(screen.getByText("Publicación agregada")).toBeInTheDocument();
    expect(screen.queryByText("AGR")).not.toBeInTheDocument();
  });

  it("un estado sin traducción no se publica: ni el código ni un rótulo inventado", async () => {
    await pintar(anuncio({ estado: "ADM" }));

    expect(screen.queryByText("ADM")).not.toBeInTheDocument();
  });

  it.each([
    ["pscp", "Plataforma de Serveis de Contractació Pública"],
    ["ted", "Diario Oficial de la Unión Europea (TED)"],
  ])("cita la fuente de verdad (%s), no PLACSP para todas", async (fuente, nombre) => {
    await pintar(anuncio({ fuente }));

    expect(screen.getAllByText(nombre).length).toBeGreaterThan(0);
    expect(screen.queryByText(/PLACSP/)).not.toBeInTheDocument();
  });

  it("el anuncio oficial se enlaza solo si la fuente dio una dirección web", async () => {
    await pintar(anuncio({ url: "https://contrataciondelestado.es/anuncio/1" }));
    expect(screen.getByRole("link", { name: /Ver el anuncio oficial/ })).toHaveAttribute(
      "href",
      "https://contrataciondelestado.es/anuncio/1",
    );

    cleanup();
    await pintar(anuncio({ url: "javascript:alert(1)" }));
    expect(screen.queryByRole("link", { name: /Ver el anuncio oficial/ })).not.toBeInTheDocument();
  });

  it("rotula como cerrado el plazo vencido, sin prometer que sigue abierto", async () => {
    await pintar(anuncio({ estado: "AGR", fecha_limite: "2026-03-03" }));

    expect(screen.getByText("Plazo cerrado")).toBeInTheDocument();
    expect(screen.getByText("3 mar 2026")).toBeInTheDocument();
    expect(screen.queryByText("Fecha límite")).not.toBeInTheDocument();
    expect(screen.queryByText(/Hasta el/)).not.toBeInTheDocument();
  });

  it("mantiene el rótulo normal mientras el plazo sigue vivo", async () => {
    await pintar(anuncio({ fecha_limite: "2026-12-31" }));

    expect(screen.getByText("Fecha límite")).toBeInTheDocument();
    expect(screen.getByText("quedan 125 días")).toBeInTheDocument();
    expect(screen.queryByText("Plazo cerrado")).not.toBeInTheDocument();
  });

  it("no promete días en una anulada cuya fecha aún no ha pasado", async () => {
    await pintar(anuncio({ estado: "ANUL", fecha_limite: "2026-08-30" }));

    expect(screen.getByText("Ya no admite ofertas")).toBeInTheDocument();
    expect(screen.queryByText(/quedan/)).not.toBeInTheDocument();
  });

  it("ofrece el canal de solicitud que existe, no el registro apagado", async () => {
    await pintar(anuncio());

    // El alta self-service está apagada en producción: el CTA principal tiene
    // que llevar al formulario de solicitud, no a /login.
    const solicitar = screen.getByRole("link", { name: "Solicita acceso" });
    expect(solicitar).toHaveAttribute("href", "/#solicitar-acceso");
  });

  it("degrada /login a salida secundaria para quien ya tiene cuenta", async () => {
    await pintar(anuncio());

    const login = screen.getByRole("link", { name: "Ya tengo cuenta" });
    expect(login).toHaveAttribute("href", "/login?utm_source=publico&utm_content=ficha");
  });

  it("recorta el título de los metadatos entre palabras, no a mitad de una", async () => {
    vi.mocked(obtenerLicitacion).mockResolvedValue(
      anuncio({
        titulo:
          "Contratación del servicio de mantenimiento evolutivo y correctivo de la plataforma de administración electrónica",
      }),
    );
    const meta = await ficha.generateMetadata({
      params: Promise.resolve({ ccaa: "cataluna", slug: "redes", ref: "abc123" }),
    });

    const esperado = "Contratación del servicio de mantenimiento evolutivo y…";
    expect(meta.title).toBe(esperado);
    expect(meta.openGraph?.title).toBe(esperado);
    expect(meta.twitter?.title).toBe(esperado);
  });

  it("se sirve desde la caché ISR: nada en el build, todo en su primera visita", async () => {
    // Declaraba `revalidate` y se renderizaba en cada petición: a una ruta
    // dinámica le hace falta además `generateStaticParams`, aunque sea vacía.
    expect(await ficha.generateStaticParams()).toEqual([]);
    expect(ficha.dynamicParams).toBe(true);
    expect(ficha.revalidate).toBe(3600);
  });
});
