/** La ficha completa de /detalle: el marco (volver, anterior/siguiente, carga y error) y lo que enseña sin pestañas. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth, apiMutate } = vi.hoisted(() => ({
  fetchWithAuth: vi.fn(),
  apiMutate: vi.fn(),
}));

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
  apiMutate,
}));
vi.mock("@/components/ficha/ficha-oportunidad", () => ({
  OportunidadBoton: () => <button type="button">Abrir oportunidad</button>,
  DossierBoton: () => <button type="button">Dossier PDF</button>,
  ExtraerPliegoBoton: () => null,
  useDossier: () => ({ generando: false, descargar: vi.fn() }),
  useExtraerPliego: () => ({ extrayendo: false, disponible: true, extraer: vi.fn() }),
}));
const rol = vi.hoisted(() => ({ activo: "member" }));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: () => true,
  useRolActivo: () => rol.activo,
}));
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => null }));

import { DetalleFichaCompleta } from "../_components/detalle-ficha-completa";
import { ApiError } from "@/lib/api-client";

const LICITACION: LicitacionDetail = {
  id_externo: "PLACSP-1",
  titulo: "Mantenimiento de la plataforma de tramitación",
  organo_contratacion: "Dirección General de Sistemas",
  importe: 1_248_000,
  estado: "PUB",
  fecha_publicacion: "2026-09-22",
  ccaa: "Andalucía",
  cpv: "72267000",
  url: "https://contrataciondelestado.es/x",
  fuente: "placsp",
  tecnologia: null,
  tipo_contrato: null,
  provincia: "Sevilla",
  fecha_limite: "2026-10-13",
  fecha_inicio: "2027-01-01",
  fecha_fin: "2028-12-31",
  descripcion: null,
  score: 78.4,
  band: "Caliente",
};

const SIN_PERFIL = { afinidad_origen: "ninguno", perfil: "ok" } as LicitacionDetail["score_signals"];

const pendiente = () => new Promise(() => {});

function pintar(props: Partial<React.ComponentProps<typeof DetalleFichaCompleta>> = {}) {
  const handlers = { onIr: vi.fn(), onVolver: vi.fn(), onReintentar: vi.fn() };
  render(
    <DetalleFichaCompleta
      idExterno="PLACSP-1"
      licitacion={LICITACION}
      error={null}
      pasos={{ posicion: null, anterior: null, siguiente: null }}
      {...handlers}
      {...props}
    />,
    { wrapper: conProveedores() },
  );
  return handlers;
}

beforeEach(() => {
  rol.activo = "member";
  // Los bloques de la ficha y la visita (`POST /visita`) se quedan cargando: aquí se mira el marco.
  fetchWithAuth.mockReset().mockImplementation(pendiente);
  apiMutate.mockImplementation(pendiente);
});

describe("DetalleFichaCompleta", () => {
  it("enseña la cabecera, las cifras, la cronología y las secciones con su índice, sin pestañas", async () => {
    fetchWithAuth.mockImplementation((url: string) =>
      url.includes("/eventos") ? Promise.resolve({ items: [] }) : pendiente(),
    );
    pintar();
    const ficha = within(screen.getByRole("article", { name: /Mantenimiento de la plataforma/ }));
    expect(ficha.getByText("Dirección General de Sistemas")).toBeInTheDocument();
    expect(ficha.getByText("Ofertas esperadas")).toBeInTheDocument();
    expect(ficha.getByText("Comunidad autónoma")).toBeInTheDocument();
    const cronologia = within(await ficha.findByRole("list", { name: "Cronología del expediente" }));
    expect(cronologia.getByText("Hoy")).toBeInTheDocument();
    expect(cronologia.getByText("Fin")).toBeInTheDocument();
    expect(screen.queryByRole("tablist", { name: "Secciones de la ficha" })).not.toBeInTheDocument();

    // Las mismas, y en el mismo orden, que las pestañas del inspector.
    const secciones = ["Resumen", "Requisitos", "Guion", "Competencia", "Documentos"];
    const indice = within(screen.getByRole("navigation", { name: "Secciones de la ficha" }));
    expect(indice.getAllByRole("link").map((enlace) => [enlace.textContent, enlace.getAttribute("href")])).toEqual(
      secciones.map((nombre) => [nombre, `#ficha-${nombre.toLowerCase()}`]),
    );
    for (const name of secciones) expect(screen.getByRole("region", { name })).toBeInTheDocument();
    // Apiladas las columnas, el orden del documento es el que se lee: la cronología no cae bajo los datos básicos.
    const resumen = within(screen.getByRole("region", { name: "Resumen" })).getAllByRole("heading", { level: 3 });
    const titulos = resumen.map((titulo) => titulo.textContent);
    expect(titulos.filter((t) => t === "Cronología" || t === "Lo esencial")).toEqual(["Cronología", "Lo esencial"]);
    // Con la publicación oficial sin leer no se sabe si su aviso TED tiene lotes.
    expect(screen.queryByText("Un solo contrato, sin división en lotes.")).not.toBeInTheDocument();
  });

  it("dice que es un solo contrato cuando la publicación oficial no trae lotes", async () => {
    fetchWithAuth.mockImplementation((url: string) => {
      if (url.includes("/condiciones-oficiales")) return Promise.resolve({ licitacion_id: "PLACSP-1", ambitos: [] });
      if (url.includes("/ficha-pliego")) return Promise.reject(new ApiError(404, "sin ficha"));
      return pendiente();
    });
    pintar();
    expect(await screen.findByText("Un solo contrato, sin división en lotes.")).toBeInTheDocument();
  });

  it("pasa a la anterior o la siguiente de la lista, y dice dónde está", () => {
    const anterior = { indice: 1, id: "A" };
    const { onIr } = pintar({ pasos: { posicion: { indice: 2, total: 25 }, anterior, siguiente: null } });
    expect(screen.getByText("3 de 25")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Licitación anterior" }));
    const siguiente = screen.getByRole("button", { name: "Licitación siguiente" });
    expect(siguiente).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(siguiente);
    expect(onIr).toHaveBeenCalledExactlyOnceWith(anterior);
  });

  it("fuera de la lista no hay flechas ni posición", () => {
    pintar();
    expect(screen.queryByRole("button", { name: /^Licitación (anterior|siguiente)$/ })).not.toBeInTheDocument();
  });

  it("si la puntuación se hizo sin el perfil de la empresa, lo avisa con el camino a completarlo", () => {
    pintar({ licitacion: { ...LICITACION, score_signals: SIN_PERFIL } });
    const aviso = screen.getByRole("note");
    expect(aviso).toHaveTextContent("No nos consta a qué se dedica tu empresa");
    expect(within(aviso).getByRole("link", { name: "Completar mi perfil" })).toHaveAttribute("href", "/mi-perfil");
  });

  it("con «Solo lectura» ese aviso dice a quién pedirlo, sin un enlace que no le deja guardar", () => {
    rol.activo = "viewer";
    pintar({ licitacion: { ...LICITACION, score_signals: SIN_PERFIL } });
    const aviso = screen.getByRole("note");
    expect(aviso).toHaveTextContent("Pide a quien administra tu equipo que lo elija en Equipo.");
    expect(within(aviso).queryByRole("link")).not.toBeInTheDocument();
  });

  it("deja a la vista el dossier y el enlace al portal, con abrir la oportunidad por delante", () => {
    pintar();
    const ficha = screen.getByRole("article");
    expect(within(ficha).getByRole("button", { name: "Abrir oportunidad" })).toBeInTheDocument();
    expect(within(ficha).getByRole("button", { name: "Dossier PDF" })).toBeInTheDocument();
    expect(within(ficha).getAllByRole("link", { name: /PLACSP/ })[0]).toHaveAttribute("href", LICITACION.url);
    expect(within(ficha).queryByRole("button", { name: "Reportar dato" })).not.toBeInTheDocument();
  });

  it("«Volver a la tabla» sale de la ficha", () => {
    const { onVolver } = pintar();
    fireEvent.click(screen.getByRole("button", { name: "Volver a la tabla" }));
    expect(onVolver).toHaveBeenCalledOnce();
  });

  it("mientras carga reserva el alto, y un fallo se dice con Reintentar", () => {
    pintar({ licitacion: null });
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    cleanup();

    const { onReintentar } = pintar({ licitacion: null, error: new Error("boom") });
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo cargar la licitación");
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(onReintentar).toHaveBeenCalledOnce();
    // El botón se va al reintentar: el foco, a la ficha, que sigue ahí cuando llega.
    expect(screen.getByRole("region", { name: "Ficha completa de la licitación" })).toHaveFocus();
  });
});
