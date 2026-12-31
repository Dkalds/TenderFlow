/** La ficha: cinco vistas, qué se pide al entrar y qué se abre encima. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { pedidas, respuesta } from "@/test/respuesta-api";

const h = vi.hoisted(() => ({ params: { id: "9" } }));
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useParams: () => h.params,
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { DESCARGA, FICHA, montarFicha, pulsar, TEST_LENTO } from "./montar-ficha";

const pestana = (name: RegExp) => screen.findByRole("tab", { name }, DESCARGA);

beforeEach(() => {
  h.params.id = "9";
});
afterEach(() => {
  window.location.hash = "";
});

describe("las cinco vistas", TEST_LENTO, () => {
  it("cada pestaña dice cómo está su parte sin abrirla", async () => {
    montarFicha({ pursuit: { status: "preparing", decision: "go", offer_price_eur: 785_000 } });
    expect(await pestana(/^Encaje cumple 7 de 9 requisitos$/)).toBeInTheDocument();
    expect(await pestana(/^Oferta 1 de 2 documentos listos$/)).toBeInTheDocument();
    expect(await pestana(/^Expediente dura 24 meses$/)).toBeInTheDocument();
    expect(await pestana(/^Precio oferta prevista de 785/)).toBeInTheDocument();
    expect(await pestana(/^Resumen Preparando oferta$/)).toHaveAttribute("aria-selected", "true");
  });

  it("lo que no ha llegado o no consta se queda en blanco, no en cero", async () => {
    montarFicha({ api: { [`GET ${FICHA}/checklist`]: respuesta(500, {}), [`GET ${FICHA}/kit`]: respuesta(500, {}) } });
    expect(await pestana(/^Encaje$/)).toBeInTheDocument();
    expect(await pestana(/^Oferta$/)).toBeInTheDocument();
  });

  it("el contenido es el panel de su pestaña, y solo la activa está en el orden de tabulación", async () => {
    montarFicha();
    const activa = await pestana(/^Resumen/);
    expect(activa).toHaveAttribute("aria-controls", screen.getByRole("tabpanel").id);
    expect(activa).toHaveAttribute("tabindex", "0");
    expect(await pestana(/^Encaje/)).toHaveAttribute("tabindex", "-1");
  });

  it("lo de las otras vistas no se pide hasta abrirlas, y el foco va a su pestaña", async () => {
    const { fetchMock } = montarFicha();
    const precio = await pestana(/^Precio/);
    await screen.findByRole("heading", { name: "Para decidir" });
    expect(pedidas(fetchMock, "escenarios-precio")).toEqual([]);

    fireEvent.click(precio);
    expect(precio).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("heading", { name: "Para decidir" })).toBeNull();
    await waitFor(() => expect(pedidas(fetchMock, "escenarios-precio")).not.toEqual([]), DESCARGA);
    await waitFor(() => expect(precio).toHaveFocus());
  });

  it.each([
    ["precio", /^Precio/],
    ["pliego", /^Encaje/],
    ["adjuntos", /^Oferta/],
    ["no-existe", /^Resumen/],
  ])("?tab=%s abre su vista, también con los enlaces de antes", async (tab, nombre) => {
    montarFicha({ url: `?tab=${tab}` });
    expect(await pestana(nombre)).toHaveAttribute("aria-selected", "true");
  });
});

describe("la conversación", TEST_LENTO, () => {
  it("se abre encima de la vista que haya y, al cerrarla, se vuelve a ella", async () => {
    montarFicha({ url: "?tab=precio", pursuit: { comments_count: 2 } });
    await pulsar("Conversación, 2 mensajes");
    const panel = await screen.findByRole("dialog", { name: "Conversación e historial" }, DESCARGA);
    fireEvent.click(within(panel).getByRole("button", { name: "Cerrar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await pestana(/^Precio/)).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(screen.getByRole("button", { name: "Conversación, 2 mensajes" })).toHaveFocus());
  });

  it("el enlace de un aviso la abre sobre Resumen, y al cerrarla no vuelve a salir", async () => {
    montarFicha({ url: "?tab=conversacion" });
    const panel = await screen.findByRole("dialog", { name: "Conversación e historial" }, DESCARGA);
    fireEvent.click(within(panel).getByRole("button", { name: "Cerrar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await pestana(/^Resumen/)).toHaveAttribute("aria-selected", "true");
  });

  it("el historial nombra a quien lo hizo", async () => {
    const events = [
      {
        id: 1,
        event_type: "pursuit.updated",
        created_at: "2026-10-01T10:00:00Z",
        actor_user_id: 5,
        payload: { changes: { status: { from: "identified", to: "qualifying" } } },
      },
    ];
    montarFicha({ url: "?tab=conversacion", pursuit: { events: events as never } });
    const panel = await screen.findByRole("dialog", {}, DESCARGA);
    fireEvent.click(within(panel).getByRole("tab", { name: "Historial" }));
    expect(await within(panel).findByText(/Ana Gómez/)).toBeInTheDocument();
  });
});

describe("al abrir", TEST_LENTO, () => {
  it("mientras llega la oportunidad ya se pide lo que solo depende del id", async () => {
    const { fetchMock } = montarFicha({ api: { [`GET ${FICHA}`]: () => new Promise(() => undefined) } });
    await waitFor(() => {
      for (const parte of ["/checklist", "/kit", "/tasks", "/go-no-go", "/etiquetas"]) {
        expect(pedidas(fetchMock, parte), parte).not.toEqual([]);
      }
    });
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("un id que no es de oportunidad no adelanta nada", async () => {
    h.params.id = "no-es-un-id";
    const { fetchMock } = montarFicha();
    expect(await screen.findByText("No se pudo abrir esta oportunidad", {}, DESCARGA)).toBeInTheDocument();
    expect(pedidas(fetchMock, "/checklist")).toEqual([]);
  });

  it("una relectura que falla no tira la ficha", async () => {
    const { cliente, servidor } = montarFicha();
    await screen.findByRole("heading", { name: "Para decidir" });
    servidor.api[`GET ${FICHA}`] = respuesta(503, { detail: "caída" });
    await cliente.invalidateQueries();
    expect(await screen.findByText("No se pudo actualizar: lo que ves puede ser antiguo")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Para decidir" })).toBeInTheDocument();
  });

  it("la pestaña del navegador dice de qué oportunidad es, sin la fórmula del título", async () => {
    montarFicha({ pursuit: { tender_title: "Servicio de mantenimiento de la plataforma documental" } });
    await waitFor(() => expect(document.title).toMatch(/plataforma documental · 2026\/0410 \| Outvey$/));
  });

  it("#tareas-oferta abre las tareas en Resumen", async () => {
    window.location.hash = "#tareas-oferta";
    montarFicha();
    expect(await screen.findByRole("button", { name: "Todas las tareas" }, DESCARGA)).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });
});
