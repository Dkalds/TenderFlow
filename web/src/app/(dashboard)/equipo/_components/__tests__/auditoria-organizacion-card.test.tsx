/** Rastro de auditoría de la organización en Equipo → Actividad (CU-32). */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";

import { filasDeCsv } from "../../_hooks/use-auditoria-organizacion";
import { AuditoriaOrganizacionCard } from "../auditoria-organizacion-card";

const { toastSuccess, toastWarning, descargarBlob } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastWarning: vi.fn(),
  descargarBlob: vi.fn(),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: vi.fn(), warning: toastWarning } }));
vi.mock("@/lib/export", () => ({ descargarBlob }));

const entrada = (id: number, event_type: string, actor: number | null, outcome = "success") =>
  ({
    id,
    ts: `2026-10-2${id}T10:00:00+00:00`,
    event_type,
    actor_user_id: actor,
    outcome,
    resource: "org:7",
    detail: `user_id=${actor ?? ""}`,
  }) as Schemas["AuditEntryOut"];

const PAGINA_1 = {
  items: [entrada(3, "go_no_go.weights_updated", 1), entrada(2, "org.member_added", 99)],
  next_cursor: "c2",
  has_more: true,
  limit: 50,
};
const PAGINA_2 = {
  items: [entrada(1, "evento.desconocido", null, "failure")],
  next_cursor: null,
  has_more: false,
  limit: 50,
};
const MIEMBROS = [{ user_id: 1, display_name: "Ana Dueña", email: "ana@example.com", role: "owner", status: "active" }];
const CSV = "id,ts,event_type\n1,2026-10-21,org.created\n";

/** Pinta la tarjeta con la API doblada y devuelve las URLs del rastro pedidas hasta ahora. */
function pintar({ csv = CSV, rastro }: { csv?: string; rastro?: Response } = {}) {
  const fn = vi.fn(async (...llamada: unknown[]) => {
    const url = callUrl(llamada);
    if (url.startsWith("/api/v1/organizations/7/members")) return jsonResponse(MIEMBROS);
    if (!url.startsWith("/api/v1/organizations/7/audit")) return jsonResponse({ detail: "no esperada" }, 404);
    if (rastro) return rastro;
    if (url.includes("formato=csv")) return new Response(csv, { headers: { "Content-Type": "text/csv" } });
    return jsonResponse(url.includes("cursor=c2") ? PAGINA_2 : PAGINA_1);
  });
  vi.stubGlobal("fetch", fn);
  render(<AuditoriaOrganizacionCard organizationId={7} />, { wrapper: conProveedores() });
  return () => fn.mock.calls.map(callUrl).filter((url) => url.includes("/audit"));
}

const descargar = () => screen.getByRole("button", { name: /Descargar CSV/ });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("AuditoriaOrganizacionCard", () => {
  it("nombra cada evento y a su actor, y pagina con el cursor de la API", async () => {
    const urls = pintar();

    const tabla = await screen.findByRole("table", { name: "Rastro de auditoría de la organización" });
    const pesos = within(tabla).getByRole("row", { name: /Cambió los pesos del go\/no-go/ });
    await waitFor(() => expect(pesos).toHaveTextContent("Ana Dueña"));
    // Quien ya no es miembro se queda con su id.
    expect(within(tabla).getByRole("row", { name: /Añadió un miembro/ })).toHaveTextContent("Usuario #99");

    fireEvent.click(screen.getByRole("button", { name: "Cargar más" }));
    const ultima = await within(tabla).findByRole("row", { name: /evento\.desconocido/ });
    expect(ultima).toHaveTextContent("Sistema");
    expect(ultima).toHaveTextContent("No se completó");
    expect(screen.getByText("No hay eventos anteriores en este rango.")).toBeInTheDocument();
    expect(urls()).toEqual([
      "/api/v1/organizations/7/audit?limit=50",
      "/api/v1/organizations/7/audit?limit=50&cursor=c2",
    ]);
  });

  it("las fechas acotan la consulta, y un rango al revés no se pide", async () => {
    const urls = pintar();
    await screen.findByRole("table");

    fireEvent.change(screen.getByLabelText("Desde"), { target: { value: "2026-10-01" } });
    await waitFor(() => expect(urls()).toContain("/api/v1/organizations/7/audit?desde=2026-10-01&limit=50"));

    const antes = urls().length;
    fireEvent.change(screen.getByLabelText("Hasta"), { target: { value: "2026-09-01" } });
    expect(await screen.findByText("Es anterior a «Desde».")).toBeInTheDocument();
    expect(descargar()).toBeDisabled();
    expect(urls()).toHaveLength(antes);
  });

  it("descarga el CSV que genera la API para el mismo rango", async () => {
    const urls = pintar();
    await screen.findByRole("table");
    fireEvent.change(screen.getByLabelText("Hasta"), { target: { value: "2026-10-22" } });

    fireEvent.click(descargar());
    await waitFor(() => expect(descargarBlob).toHaveBeenCalled());
    expect(urls()).toContain("/api/v1/organizations/7/audit?hasta=2026-10-22&formato=csv&limit=500");
    expect(descargarBlob.mock.calls[0][0]).toBe("auditoria-organizacion-7.csv");
    expect(descargarBlob.mock.calls[0][2]).toBe("auditoria-organizacion");
    expect(toastSuccess).toHaveBeenCalledWith("CSV descargado: 1 eventos.");
  });

  it("un CSV que llega al tope de filas lo avisa para que se acote por fechas", async () => {
    pintar({ csv: "id\n" + "1\n".repeat(500) });
    await screen.findByRole("table");
    fireEvent.click(descargar());
    await waitFor(() => expect(toastWarning).toHaveBeenCalled());
    expect(toastWarning.mock.calls[0][0]).toMatch(/500 eventos más recientes del rango/);
  });

  it("sin eventos lo dice", async () => {
    pintar({ rastro: jsonResponse({ ...PAGINA_2, items: [] }) });
    expect(await screen.findByText("Todavía no hay nada registrado")).toBeInTheDocument();
  });

  it("si la API lo niega, lo enseña con reintentar", async () => {
    pintar({ rastro: jsonResponse({ detail: "Solo owner o admin pueden leer el rastro." }, 403) });
    const aviso = await screen.findByRole("alert");
    expect(within(aviso).getByText("No se pudo cargar el rastro de auditoría")).toBeInTheDocument();
    expect(within(aviso).getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});

it.each([
  ["dos filas", "a,b\n1,2\n3,4\n", 2],
  ["una celda con un salto de línea", 'a,b\n1,"línea uno\nlínea dos"\n', 1],
  ["solo la cabecera", "a,b\n", 0],
  ["vacío", "", 0],
])("filasDeCsv cuenta registros sin la cabecera: %s", (_caso, csv, filas) => {
  expect(filasDeCsv(csv)).toBe(filas);
});
