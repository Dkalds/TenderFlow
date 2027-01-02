/** Equipo › Actividad: lo que ha cambiado en el equipo y llevárselo a Excel (CU-32). */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { OrganizationMember } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";
import { callUrl, respuesta, servir } from "@/test/respuesta-api";
import { filasDeCsv } from "../../../_hooks/use-auditoria-organizacion";
import { contarCambio } from "../../../_lib/cambios-equipo";
import { Cambios } from "../cambios";

const { toastSuccess, toastWarning, descargarBlob } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastWarning: vi.fn(),
  descargarBlob: vi.fn(),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: vi.fn(), warning: toastWarning } }));
vi.mock("@/lib/export", () => ({ descargarBlob }));

type Entrada = Schemas["AuditEntryOut"];
const entrada = (id: number, event_type: string, actor: number | null, extra: Partial<Entrada> = {}) =>
  ({
    id,
    ts: `2026-10-2${id}T10:00:00+00:00`,
    event_type,
    actor_user_id: actor,
    outcome: "success",
    resource: "org:7",
    detail: "{}",
    ...extra,
  }) as Entrada;
const pagina = (items: Entrada[], next_cursor: string | null = null) => ({
  items,
  next_cursor,
  has_more: next_cursor != null,
  limit: 50,
});
const PAGINA_1 = pagina([entrada(3, "go_no_go.weights_updated", 1), entrada(2, "org.nifs_updated", 99)], "c2");
const PAGINA_2 = pagina([entrada(1, "evento.desconocido", null, { outcome: "failure" })]);
const MIEMBROS = [
  { user_id: 1, display_name: "Ana Dueña", email: "ana@example.com", role: "owner", status: "active" },
  // Quien ya salió sigue teniendo nombre: es quien lo hizo.
  { user_id: 5, display_name: "Pablo Gil", email: "pablo@example.com", role: "member", status: "revoked" },
] as OrganizationMember[];
const CSV = "id,ts,event_type\n1,2026-10-21,org.created\n";

const onVer = vi.fn();

/** Pinta los cambios con la API doblada y devuelve las URLs del rastro pedidas hasta ahora. */
function pintar({
  csv = CSV,
  rastro,
  conexiones = [],
}: { csv?: string; rastro?: Response; conexiones?: object[] } = {}) {
  const fetchMock = servir((url) => {
    if (url === "/api/v1/webhooks?organization_id=7") return conexiones;
    if (url.startsWith("/api/v1/organizations/7/members")) return MIEMBROS;
    if (!url.startsWith("/api/v1/organizations/7/audit")) return respuesta(404, { detail: "no esperada" });
    if (rastro) return rastro;
    if (url.includes("formato=csv")) return new Response(csv, { headers: { "Content-Type": "text/csv" } });
    return url.includes("cursor=c2") ? PAGINA_2 : PAGINA_1;
  });
  render(<Cambios organizationId={7} onVer={onVer} />, { wrapper: conProveedores() });
  return () => fetchMock.mock.calls.map(callUrl).filter((url) => url.includes("/audit"));
}

const lista = () => screen.findByRole("list");
const descargar = () => screen.getByRole("button", { name: "Descargar los cambios" });

beforeEach(() => {
  for (const espia of [onVer, toastSuccess, toastWarning, descargarBlob]) espia.mockReset();
});

describe("Cambios", () => {
  it("cuenta quién cambió qué, lleva a donde se ve y pagina con el cursor de la API", async () => {
    const urls = pintar();

    expect(await screen.findByText("Ana cambió los pesos de la decisión")).toBeInTheDocument();
    // De quien no se sabe el nombre queda su número: no se inventa.
    expect(screen.getByText("Usuario 99 cambió los NIF de la empresa")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Ver: Ana cambió los pesos/ }));
    expect(onVer).toHaveBeenCalledWith("metodo", "#pesos");

    fireEvent.click(screen.getByRole("button", { name: "Ver los anteriores" }));
    const ultima = within(await lista()).getAllByRole("listitem");
    await waitFor(() => expect(within(screen.getByRole("list")).getAllByRole("listitem")).toHaveLength(3));
    expect(ultima.length).toBeGreaterThan(1);
    expect(screen.getByText(/Sistema evento\.desconocido/)).toHaveTextContent("No se completó");
    expect(screen.queryByRole("button", { name: "Ver los anteriores" })).toBeNull();
    expect(urls()).toEqual([
      "/api/v1/organizations/7/audit?limit=50",
      "/api/v1/organizations/7/audit?limit=50&cursor=c2",
    ]);
  });

  it("un programa que no recibe los avisos se dice encima y lleva a arreglarlo", async () => {
    const crm = { id: 5, name: "CRM", formato: "json", active: true, last_status: 500 };
    pintar({ conexiones: [crm, { ...crm, id: 4, name: "Slack", last_status: 200 }] });
    expect(await screen.findByText("CRM no responde")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Arreglar" }));
    expect(onVer).toHaveBeenCalledWith("integraciones");
  });

  it("las fechas acotan la consulta, y un rango al revés no se pide", async () => {
    const urls = pintar();
    await lista();

    fireEvent.change(screen.getByLabelText("Desde"), { target: { value: "2026-10-01" } });
    await waitFor(() => expect(urls()).toContain("/api/v1/organizations/7/audit?desde=2026-10-01&limit=50"));

    const antes = urls().length;
    fireEvent.change(screen.getByLabelText("Hasta"), { target: { value: "2026-09-01" } });
    expect(await screen.findByText("Es anterior a «Desde».")).toBeInTheDocument();
    expect(descargar()).toBeDisabled();
    expect(urls()).toHaveLength(antes);
  });

  it("descarga el fichero que genera la API para el mismo rango", async () => {
    const urls = pintar();
    await lista();
    fireEvent.change(screen.getByLabelText("Hasta"), { target: { value: "2026-10-22" } });

    fireEvent.click(descargar());
    await waitFor(() => expect(descargarBlob).toHaveBeenCalled());
    expect(urls()).toContain("/api/v1/organizations/7/audit?hasta=2026-10-22&formato=csv&limit=500");
    expect(descargarBlob.mock.calls[0][0]).toBe("cambios-equipo-7.csv");
    expect(descargarBlob.mock.calls[0][2]).toBe("auditoria-organizacion");
    expect(toastSuccess).toHaveBeenCalledWith("Descargado: 1 cambio.");
  });

  it("si el fichero llega al tope, avisa para que se acote por fechas", async () => {
    pintar({ csv: "id\n" + "1\n".repeat(500) });
    await lista();
    fireEvent.click(descargar());
    await waitFor(() => expect(toastWarning).toHaveBeenCalled());
    expect(toastWarning.mock.calls[0][0]).toMatch(/500 cambios más recientes/);
  });

  it("sin cambios lo dice", async () => {
    pintar({ rastro: respuesta(200, pagina([])) });
    expect(await screen.findByText("Todavía no ha cambiado nada")).toBeInTheDocument();
  });

  it("si la API lo niega, lo enseña con reintentar", async () => {
    pintar({ rastro: respuesta(403, { detail: "Solo owner o admin pueden leer el rastro." }) });
    const aviso = await screen.findByRole("alert");
    expect(within(aviso).getByText("No se pudo cargar lo que ha cambiado")).toBeInTheDocument();
    expect(within(aviso).getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});

describe("contarCambio", () => {
  const contar = (tipo: string, detalle: unknown, actor = 1) =>
    contarCambio(entrada(1, tipo, actor, { detail: JSON.stringify(detalle) }), MIEMBROS);

  it.each([
    ["org.member_removed", { user_id: 5, role: "member", status: "revoked" }, "sacó del equipo a Pablo"],
    ["org.member_role_changed", { user_id: 5, role: "admin" }, "puso a Pablo como «Administrador»"],
    ["org.member_added", { user_id: 5, role: "viewer" }, "añadió a Pablo como «Solo lectura»"],
    ["org.member_added", { user_id: 1, role: "member" }, "entró en el equipo como «Miembro»"],
    ["org.settings_updated", { campos: ["plantilla_tareas"] }, "cambió las tareas de cada oferta"],
    ["org.settings_updated", { campos: ["ccaas", "cpvs"] }, "cambió los ajustes del equipo"],
    ["go_no_go.weights_updated", { umbral: 3.5 }, "cambió los pesos y dejó el corte en 3,5 de 5"],
    ["api_key.created", { name: "CRM" }, "creó la clave de API «CRM»"],
    ["export.share_link_created", {}, "creó un enlace para el comité"],
    ["pursuit.imported", { importadas: 42, filas: 50 }, "importó 42 ofertas pasadas desde una hoja"],
    ["watchlist_rule.updated", {}, "cambió una alerta"],
    ["watchlist_rule.deleted", {}, "borró una alerta"],
  ])("%s con %j", (tipo, detalle, que) => {
    expect(contar(tipo, detalle)).toMatchObject({ quien: "Ana", que });
  });

  it("un detalle antiguo, que no era JSON, no rompe la frase", () => {
    expect(contarCambio(entrada(1, "org.member_removed", 1, { detail: "user_id=5" }), MIEMBROS).que).toBe(
      "sacó del equipo a alguien",
    );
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
