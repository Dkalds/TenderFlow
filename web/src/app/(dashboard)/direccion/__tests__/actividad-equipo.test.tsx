/**
 * La pestaña «Actividad del equipo», sobre `GET /pursuits/actividad`: las páginas
 * se acumulan con el cursor del backend y ningún evento se descarta por no tener
 * nombre legible ni actor.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";

const { apiGet, miembros } = vi.hoisted(() => ({ apiGet: vi.fn(), miembros: { data: [] as unknown[] } }));

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/api-client", () => ({ apiGet }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useOrganizationMembers: () => miembros,
}));

import { ActividadEquipo } from "@/app/(dashboard)/direccion/_components/actividad-equipo";
import { cambiosSinRepetir, etiquetaCambio, verboDeEvento } from "@/app/(dashboard)/direccion/_lib/actividad";

const item = (id: number, extra: Record<string, unknown> = {}) => ({
  id,
  pursuit_id: 100 + id,
  licitacion_id: `ES-${id}`,
  titulo: `Servicio SAP ${id}`,
  evento: "pursuit.updated",
  actor: "Ana López",
  cuando: "2026-09-08T19:30:44+00:00",
  ...extra,
});

const pagina = (items: unknown[], siguiente_cursor: number | null = null) => ({
  organization_id: 21,
  items,
  siguiente_cursor,
  filtrado_por_rol: false,
});

const pintar = () => render(<ActividadEquipo organizationId={21} />, { wrapper: conProveedores() });

/** La petición del feed, con lo que cambie de su query. */
const peticion = (query: { usuario?: number; antes_de_id?: number } = {}) => [
  "/api/v1/pursuits/actividad",
  { params: { query: { organization_id: 21, usuario: undefined, antes_de_id: undefined, limit: 50, ...query } } },
];

afterEach(() => {
  apiGet.mockReset();
  miembros.data = [];
  irA("/direccion?vista=actividad");
});

describe("ActividadEquipo", () => {
  it("pide el feed de la organización activa y pinta quién hizo qué", async () => {
    apiGet.mockResolvedValue(pagina([item(2, { evento: "pursuit.created" }), item(1, { actor: null })]));
    pintar();

    expect(await screen.findByText("abrió la oportunidad")).toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledWith(...peticion());
    expect(screen.getByRole("link", { name: "Servicio SAP 2" })).toHaveAttribute("href", "/oportunidades/102");
    // Una cuenta dada de baja deja el evento sin actor: se dice, no se inventa.
    expect(screen.getByText("Alguien del equipo")).toBeInTheDocument();
    expect(screen.getByText("No hay actividad anterior.")).toBeInTheDocument();
  });

  it("«Cargar más» pide la página siguiente con el cursor del backend y la acumula", async () => {
    apiGet.mockResolvedValueOnce(pagina([item(60)], 60)).mockResolvedValueOnce(pagina([item(12)]));
    pintar();

    fireEvent.click(await screen.findByRole("button", { name: "Cargar más" }));

    expect(await screen.findByText("Servicio SAP 12")).toBeInTheDocument();
    expect(screen.getByText("Servicio SAP 60")).toBeInTheDocument();
    expect(apiGet).toHaveBeenLastCalledWith(...peticion({ antes_de_id: 60 }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Cargar más" })).toBeNull());
  });

  it("sin eventos lo dice en vez de dejar la pestaña en blanco", async () => {
    apiGet.mockResolvedValue(pagina([]));
    pintar();
    expect(await screen.findByText("Sin actividad")).toBeInTheDocument();
  });

  it("el filtro por persona solo aparece cuando hay a quién filtrar", async () => {
    apiGet.mockResolvedValue(pagina([item(1)]));
    const ana = { user_id: 1, display_name: "Ana López", status: "active" };
    miembros.data = [ana];
    pintar();
    await screen.findByText("Servicio SAP 1");
    expect(screen.queryByLabelText("Filtrar por persona")).toBeNull();

    cleanup();
    miembros.data = [ana, { user_id: 2, display_name: "Luis Pérez", status: "active" }];
    pintar();
    expect(await screen.findByLabelText("Filtrar por persona")).toBeInTheDocument();
  });

  it("la persona filtrada sale de la URL y viaja en la petición", async () => {
    irA("/direccion?vista=actividad&persona=7");
    apiGet.mockResolvedValue(pagina([]));
    pintar();

    expect(await screen.findByText("Esta persona todavía no ha movido ninguna oportunidad.")).toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledWith(...peticion({ usuario: 7 }));
  });

  it("la línea dice qué cambió y los eventos se agrupan por día", async () => {
    const etapa = { campo: "status", desde: "preparing", hasta: "submitted" };
    const resultado = { campo: "outcome", desde: "pending", hasta: "lost" };
    const motivo = { campo: "outcome_reason_code", desde: null, hasta: "precio" };
    const otroDia = "2026-09-01T10:00:00+00:00";
    apiGet.mockResolvedValue(
      pagina([item(3, { cambios: [etapa] }), item(2, { cuando: otroDia, cambios: [resultado, motivo] })]),
    );
    pintar();

    expect(await screen.findByText("movió")).toBeInTheDocument();
    expect(screen.getByText("Etapa: Preparando oferta → Presentada")).toBeInTheDocument();
    expect(screen.getByText("marcó como perdida")).toBeInTheDocument();
    expect(screen.getByText("Motivo: Precio")).toBeInTheDocument();
    // El verbo ya dijo el resultado.
    expect(screen.queryByText(/^Resultado:/)).toBeNull();
    // Dos días distintos, dos encabezados.
    expect(screen.getAllByRole("heading", { level: 3 })).toHaveLength(2);
  });

  it("lo seguido de una persona en una oportunidad se nombra una vez y no pierde ningún paso ni su hora", async () => {
    const enLaMisma = { pursuit_id: 100, titulo: "Servicio SAP" };
    const etapa = { campo: "status", desde: "preparing", hasta: "submitted" };
    apiGet.mockResolvedValue(
      pagina([
        item(5, { ...enLaMisma, cambios: [etapa] }),
        item(4, { ...enLaMisma, evento: "checklist_evaluated", cuando: "2026-09-08T19:10:00+00:00" }),
        item(3, { ...enLaMisma, actor: "Luis Pérez", evento: "pursuit.created" }),
        // Dos cuentas de baja pueden ser dos personas: no se juntan.
        item(2, { ...enLaMisma, actor: null }),
        item(1, { ...enLaMisma, actor: null }),
      ]),
    );
    pintar();

    const pasos = within(await screen.findByRole("list", { name: "Paso a paso" }));
    expect(pasos.getByText("movió")).toBeInTheDocument();
    expect(pasos.getByText("Etapa: Preparando oferta → Presentada")).toBeInTheDocument();
    expect(pasos.getByText("evaluó el go/no-go")).toBeInTheDocument();
    const horas = [...document.querySelectorAll("time")].map((hora) => hora.getAttribute("datetime"));
    expect(horas).toHaveLength(5);
    expect(new Set(horas).size).toBe(2);
    expect(screen.getAllByText("Ana López")).toHaveLength(1);
    expect(screen.getAllByText("Alguien del equipo")).toHaveLength(2);
  });
});

describe("verboDeEvento", () => {
  const etapa = { campo: "status" as const, desde: "preparing", hasta: "won" };
  const resultado = { campo: "outcome" as const, desde: "pending", hasta: "won" };
  const decision = { campo: "decision" as const, desde: "pending", hasta: "no_go" };

  it.each([
    ["un tipo desconocido se enseña con su nombre técnico", "pursuit.archived", undefined, "pursuit.archived"],
    ["checklist", "checklist_evaluated", undefined, "evaluó el go/no-go de"],
    ["acta", "fila_acta_confirmada", undefined, "confirmó su empresa en el acta de"],
    ["preguntas", "pregunta_organo", undefined, "actualizó las preguntas al órgano de"],
    ["el resultado manda sobre la etapa", "pursuit.updated", [etapa, resultado], "marcó como ganada"],
    ["la etapa, sobre el tipo", "pursuit.updated", [etapa], "movió"],
    ["la decisión dice cuál fue", "pursuit.updated", [decision], "decidió NO-GO en"],
  ])("%s", (_, evento, cambios, verbo) => {
    expect(verboDeEvento(evento, cambios)).toBe(verbo);
  });
});

it("cambiosSinRepetir quita lo que dice el verbo, salvo que corrija un valor anterior", () => {
  const etapa = { campo: "status" as const, desde: "submitted", hasta: "won" };
  const ganada = { campo: "outcome" as const, desde: "pending", hasta: "won" };
  const go = { campo: "decision" as const, desde: "pending", hasta: "go" };
  expect(cambiosSinRepetir([etapa, ganada])).toEqual([etapa]);
  expect(cambiosSinRepetir([go])).toEqual([]);
  // Con resultado, el verbo es el del resultado y la decisión hay que decirla.
  expect(cambiosSinRepetir([go, ganada])).toEqual([go]);
  const correccion = { ...ganada, desde: "lost" };
  expect(cambiosSinRepetir([correccion])).toEqual([correccion]);
});

it("etiquetaCambio enseña tal cual un valor desconocido", () => {
  expect(etiquetaCambio({ campo: "status", desde: "identified", hasta: "archivada" })).toBe(
    "Etapa: Identificada → archivada",
  );
});
