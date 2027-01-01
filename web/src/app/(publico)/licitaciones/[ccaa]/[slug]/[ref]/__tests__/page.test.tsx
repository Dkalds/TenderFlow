import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import type { LicitacionPublica } from "@/lib/publico-api";
import { slugificar } from "@/lib/slug";

vi.mock("@/lib/publico-api", () => ({ obtenerLicitacion: vi.fn() }));
vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));

const { obtenerLicitacion } = await import("@/lib/publico-api");
const ficha = await import("../page");

/** Deja a la API contestando con este anuncio y devuelve las props de su ficha. */
function conAnuncio(extra: Partial<LicitacionPublica> = {}) {
  vi.mocked(obtenerLicitacion).mockResolvedValue({
    ref: "abc123",
    titulo: "Servicios de mantenimiento de redes",
    expediente: "EXP/2026/1",
    fuente: "placsp",
    ccaa: "Cataluña",
    ...extra,
  });
  const titulo = extra.titulo ?? "Servicios de mantenimiento de redes";
  return { params: Promise.resolve({ ccaa: "cataluna", slug: slugificar(titulo), ref: "abc123" }) };
}

const CANONICA = "/licitaciones/cataluna/servicios-de-mantenimiento-de-redes/abc123";

describe("FichaLicitacion", () => {
  beforeEach(() => void vi.useFakeTimers({ now: new Date("2026-08-28T10:00:00+02:00") }));

  it("traduce el estado y rotula como cerrado el plazo vencido", async () => {
    render(await ficha.default(conAnuncio({ estado: "AGR", fecha_limite: "2026-03-03" })));

    expect(screen.getByText("Publicación agregada")).toBeInTheDocument();
    expect(screen.queryByText("AGR")).not.toBeInTheDocument();
    expect(screen.getByText("Plazo cerrado")).toBeInTheDocument();
    expect(screen.getByText("3 mar 2026")).toBeInTheDocument();
    expect(screen.queryByText("Fecha límite")).not.toBeInTheDocument();
    expect(screen.queryByText(/Hasta el/)).not.toBeInTheDocument();
  });

  it("nombra el CPV con el nombre que trae el anuncio", async () => {
    const cpv_nombre = "Servicios de implementación de software";
    render(await ficha.default(conAnuncio({ cpv: "72263000-6", cpv_nombre })));
    expect(screen.getByText("CPV").nextElementSibling).toHaveTextContent(`72263000-6 ${cpv_nombre}`);
  });

  it("un estado sin traducción no se publica: ni el código ni un rótulo inventado", async () => {
    render(await ficha.default(conAnuncio({ estado: "ADM" })));

    expect(screen.queryByText("ADM")).not.toBeInTheDocument();
  });

  it.each([
    ["pscp", "Plataforma de Serveis de Contractació Pública"],
    ["ted", "Diario Oficial de la Unión Europea (TED)"],
  ])("cita la fuente de verdad (%s), no PLACSP para todas", async (fuente, nombre) => {
    render(await ficha.default(conAnuncio({ fuente })));

    expect(screen.getAllByText(nombre).length).toBeGreaterThan(0);
    expect(screen.queryByText(/PLACSP/)).not.toBeInTheDocument();
  });

  it("el anuncio oficial se enlaza solo si la fuente dio una dirección web", async () => {
    const { unmount } = render(await ficha.default(conAnuncio({ url: "https://contrataciondelestado.es/anuncio/1" })));
    expect(screen.getByRole("link", { name: /Ver el anuncio oficial/ })).toHaveAttribute(
      "href",
      "https://contrataciondelestado.es/anuncio/1",
    );

    unmount();
    render(await ficha.default(conAnuncio({ url: "javascript:alert(1)" })));
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Ver el anuncio oficial/ })).not.toBeInTheDocument();
  });

  it("mantiene el rótulo normal mientras el plazo sigue vivo", async () => {
    render(await ficha.default(conAnuncio({ fecha_limite: "2026-12-31" })));

    expect(screen.getByText("Fecha límite")).toBeInTheDocument();
    expect(screen.getByText("quedan 125 días")).toBeInTheDocument();
    expect(screen.queryByText("Plazo cerrado")).not.toBeInTheDocument();
  });

  it("no promete días en una anulada cuya fecha aún no ha pasado", async () => {
    render(await ficha.default(conAnuncio({ estado: "ANUL", fecha_limite: "2026-08-30" })));

    expect(screen.getByText("Ya no admite ofertas")).toBeInTheDocument();
    expect(screen.queryByText(/quedan/)).not.toBeInTheDocument();
  });

  it("ofrece el formulario de solicitud, y /login solo como salida para quien ya tiene cuenta", async () => {
    render(await ficha.default(conAnuncio()));

    expect(screen.getByRole("link", { name: "Solicita acceso" })).toHaveAttribute("href", "/#solicitar-acceso");
    expect(screen.getByRole("link", { name: "Ya tengo cuenta" })).toHaveAttribute(
      "href",
      "/login?utm_source=publico&utm_content=ficha",
    );
  });

  it.each([
    ["otra comunidad", { ccaa: "madrid" }],
    ["otro título", { slug: "redes" }],
    ["una referencia anterior", { ref: "viejo1" }],
  ])("una URL con %s redirige para siempre a la canónica", async (_caso, distinto) => {
    const params = { ...(await conAnuncio().params), ...distinto };

    await expect(ficha.default({ params: Promise.resolve(params) })).rejects.toMatchObject({
      digest: `NEXT_REDIRECT;replace;${CANONICA};308;`,
    });
  });

  it("recorta el título de los metadatos entre palabras, no a mitad de una", async () => {
    const meta = await ficha.generateMetadata(
      conAnuncio({
        titulo:
          "Contratación del servicio de mantenimiento evolutivo y correctivo de la plataforma de administración electrónica",
      }),
    );

    const title = "Contratación del servicio de mantenimiento evolutivo y…";
    expect(meta).toMatchObject({ title, openGraph: { title }, twitter: { title } });
  });

  it("se sirve desde la caché ISR: nada en el build, todo en su primera visita", async () => {
    // A una ruta dinámica no le basta `revalidate`: necesita `generateStaticParams`, aunque sea vacía.
    expect(await ficha.generateStaticParams()).toEqual([]);
    expect(ficha.dynamicParams).toBe(true);
    expect(ficha.revalidate).toBe(3600);
  });
});
