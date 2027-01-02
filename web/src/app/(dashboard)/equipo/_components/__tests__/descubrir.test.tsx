/** «Encuentra licitaciones para tu empresa»: de un nombre, un NIF o unos criterios a licitaciones que seguir. */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useOrganizationStore } from "@/lib/organization-store";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";
import { propuesta } from "../../__tests__/propuesta";
import Descubrir from "../descubrir";

const NIF = "B12345678"; // pragma: allowlist secret
const HISTORICO = "/api/v1/competitive/empresas/9/adjudicaciones";

const RESPUESTAS: Record<string, unknown> = {
  "/api/v1/organizations": [{ id: 1, name: "Acme", role: "owner", is_personal: false }],
  "/api/v1/empresas": { items: [{ empresa_id: 9, nombre_canonico: "Acme", nif_canonico: NIF }] },
  [HISTORICO]: {
    items: [{ tecnologia: "SAP,ERP", ccaa: "Madrid", organo_contratacion: "Ayuntamiento", cpv: "72210000" }],
  },
  "/api/v1/me/profile/propuesta": propuesta(),
  "/api/v1/meta/filters": { tecnologia: ["SAP", "ERP"], ccaa: ["Madrid"] },
  "/api/v1/licitaciones/cursor": { items: [{ id_externo: "EXP/1", titulo: "Soporte de aplicaciones" }] },
  "/api/v1/analytics/scoring": { opportunities: [] },
};

/** Pinta la búsqueda; `cambios` sustituye respuestas por ruta, también después de montar. */
function pintar(cambios: Record<string, unknown> = {}, canManage = true) {
  const api = servir((url, metodo) => {
    const ruta = url.split("?")[0];
    if (ruta === "/api/v1/watchlist/items") return metodo === "GET" ? { items: [] } : { id: 12, id_externo: "EXP/1" };
    return cambios[ruta] ?? RESPUESTAS[ruta] ?? respuesta(404, {});
  });
  render(<Descubrir canManage={canManage} />, { wrapper: conProveedores() });
  return api;
}

const EMPRESA = "Nombre o NIF de tu empresa";
const SEGUIR = { name: "Seguir Soporte de aplicaciones" };

const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const escribir = (campo: string, value: string) =>
  fireEvent.change(screen.getByLabelText(campo), { target: { value } });

function buscarEmpresa(texto: string) {
  escribir(EMPRESA, texto);
  pulsar("Buscar empresa");
}

async function elegirEmpresa(texto: string) {
  buscarEmpresa(texto);
  fireEvent.click(await screen.findByRole("button", { name: /Acme/ }));
}

it("CU-34: del NIF a una licitación y una alerta editable, sin guardar la identidad ni crear reglas", async () => {
  const api = pintar();
  await elegirEmpresa(` ${NIF} `);
  expect(pedidas(api, "/api/v1/empresas?")[0]).toContain(`q=${NIF}`);
  fireEvent.click(await screen.findByRole("button", { name: "SAP" }));
  pulsar("Madrid");
  pulsar("Ayuntamiento");
  pulsar("CPV 7221");
  fireEvent.keyDown(screen.getByRole("combobox", { name: "Tecnología" }), { key: "Enter" });
  fireEvent.click(await screen.findByRole("option", { name: /ERP/ }));
  pulsar("Ver licitaciones");
  const seguir = await screen.findByRole("button", SEGUIR);
  const [consulta] = pedidas(api, "/api/v1/licitaciones/cursor?");
  expect(consulta).toContain("tecnologia=ERP");
  expect(consulta).not.toContain(NIF);
  const enlace = screen.getByRole<HTMLAnchorElement>("link", { name: /Elegir frecuencia/ });
  expect(JSON.parse(new URL(enlace.href).searchParams.get("prefill")!)).toEqual({
    tecnologia: "ERP",
    ccaa: "Madrid",
    organo: "Ayuntamiento",
    cpv: "7221",
    plazo_min_dias: "0",
  });
  expect(escrituras(api)).toEqual([]);
  await waitFor(() => expect(seguir).toBeEnabled());
  fireEvent.click(seguir);
  await waitFor(() => expect(escrituras(api)).toEqual([["POST", "/api/v1/watchlist/items", { id_externo: "EXP/1" }]]));
});

it("permite elegir criterios a mano y rechazar la alerta aunque el histórico no responda", async () => {
  const api = pintar({ [HISTORICO]: respuesta(500, { detail: "boom" }) });
  await elegirEmpresa("Acme");
  await screen.findByText(/No se pudo consultar el histórico/);
  escribir("Palabra clave", "Soporte");
  pulsar("Ver licitaciones");
  fireEvent.click(await screen.findByRole("button", { name: "Ahora no" }));
  expect(screen.getByText(/No se ha creado ninguna alerta/)).toBeInTheDocument();
  expect(escrituras(api)).toEqual([]);
});

it("busca solo entre las abiertas que cierran desde hoy, y si no hay ninguna lo dice", async () => {
  // A las 00:30 de Madrid el día UTC es todavía ayer.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-16T00:30:00+01:00"));
  const api = pintar({ "/api/v1/licitaciones/cursor": { items: [] } });
  pulsar("Elegir criterios a mano");
  escribir("Palabra clave", " Soporte ");
  pulsar("Ver licitaciones");

  expect(await screen.findByText(/No hay licitaciones con estos filtros y cierre desde hoy/)).toBeInTheDocument();
  const [consulta] = pedidas(api, "/api/v1/licitaciones/cursor?");
  expect(Object.fromEntries(new URL(consulta.split(" ")[1], "http://x").searchParams)).toEqual({
    q: "Soporte",
    solo_abiertas: "true",
    cierre_desde: "2026-11-16",
    limit: "5",
  });
});

it.each([
  ["quien la gestiona, sí", true, 1],
  ["quien solo la lee, no, pero busca igual", false, 0],
])("guardar la empresa en la organización: %s", async (_caso, canManage, veces) => {
  pintar({}, canManage);
  await elegirEmpresa("Acme");
  fireEvent.click(await screen.findByRole("button", { name: "Madrid" }));
  if (canManage) await screen.findByRole("button", { name: "Configurar mi organización" });
  expect(screen.queryAllByText(/Importa este perfil/)).toHaveLength(veces);
  pulsar("Ver licitaciones");
  expect(await screen.findByRole("button", SEGUIR)).toBeInTheDocument();
});

it("importa lo que propone el servidor, no lo que se ve en la lista", async () => {
  useOrganizationStore.setState({ activeOrganizationId: 1 });
  const ajustes = "/api/v1/organizations/1/settings";
  const api = pintar({
    "/api/v1/me/profile/propuesta": propuesta({ nif: null, referencias: [] }),
    [ajustes]: { tecnologias: [] },
  });
  await elegirEmpresa("Acme");
  expect(await screen.findByText("Tecnologías: SAP, Oracle")).toBeInTheDocument();
  pulsar("Configurar mi organización");
  expect(await screen.findByText("Perfil guardado y alerta diaria activada")).toBeInTheDocument();
  expect(escrituras(api)).toEqual([["PUT", ajustes, { tecnologias: ["SAP", "ORACLE"] }]]);
});

it("si la propuesta falla, lo dice y se puede reintentar", async () => {
  const cambios: Record<string, unknown> = { "/api/v1/me/profile/propuesta": respuesta(500, {}) };
  pintar(cambios);
  await elegirEmpresa("Acme");
  expect(await screen.findByText("No se pudo preparar el perfil de esta empresa")).toBeInTheDocument();
  delete cambios["/api/v1/me/profile/propuesta"];
  pulsar("Reintentar");
  expect(await screen.findByRole("button", { name: "Configurar mi organización" })).toBeInTheDocument();
});

it("si buscar empresas falla, lo dice y se puede reintentar", async () => {
  const cambios: Record<string, unknown> = { "/api/v1/empresas": respuesta(500, {}) };
  pintar(cambios);
  buscarEmpresa("Acme");
  expect(await screen.findByText("No se pudieron buscar empresas")).toBeInTheDocument();
  delete cambios["/api/v1/empresas"];
  pulsar("Reintentar");
  expect(await screen.findByRole("button", { name: /Acme/ })).toBeInTheDocument();
});

it("sin coincidencias lo dice, hasta que se escribe otro nombre", async () => {
  pintar({ "/api/v1/empresas": { items: [] } });
  buscarEmpresa("Acne");
  expect(await screen.findByText(/No hay coincidencias/)).toBeInTheDocument();
  escribir(EMPRESA, "Acme");
  expect(screen.queryByText(/No hay coincidencias/)).not.toBeInTheDocument();
});

it("«Volver a buscar» deja la empresa elegida y recupera la búsqueda", async () => {
  pintar();
  await elegirEmpresa("Acme");
  expect(await screen.findByLabelText("Palabra clave")).toBeInTheDocument();
  pulsar("Volver a buscar");
  expect(screen.getByLabelText(EMPRESA)).toHaveValue("Acme");
  expect(screen.getByRole("button", { name: /Acme/ })).toBeInTheDocument();
  expect(screen.queryByLabelText("Palabra clave")).not.toBeInTheDocument();
});

it("al cambiar un criterio se retiran las licitaciones del anterior hasta que se vuelven a pedir", async () => {
  const api = pintar();
  pulsar("Elegir criterios a mano");
  escribir("Palabra clave", "Soporte");
  pulsar("Ver licitaciones");
  await screen.findByRole("button", SEGUIR);
  escribir("Palabra clave", "Redes");
  expect(screen.queryByRole("button", SEGUIR)).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /Elegir frecuencia/ })).not.toBeInTheDocument();
  expect(pedidas(api, "/api/v1/licitaciones/cursor?")).toHaveLength(1);
  pulsar("Ver licitaciones");
  expect(await screen.findByRole("button", SEGUIR)).toBeInTheDocument();
  expect(pedidas(api, "/api/v1/licitaciones/cursor?")[1]).toContain("q=Redes");
});

it("si buscar licitaciones falla, lo dice y se puede reintentar", async () => {
  const cambios: Record<string, unknown> = { "/api/v1/licitaciones/cursor": respuesta(500, {}) };
  pintar(cambios);
  pulsar("Elegir criterios a mano");
  escribir("Palabra clave", "Soporte");
  // El listado reintenta dos veces por su cuenta, al segundo y a los dos: se adelanta el reloj.
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  pulsar("Ver licitaciones");
  await act(() => vi.advanceTimersByTimeAsync(3500));
  vi.useRealTimers();
  expect(screen.getByText("Error al buscar licitaciones")).toBeInTheDocument();
  delete cambios["/api/v1/licitaciones/cursor"];
  pulsar("Reintentar");
  expect(await screen.findByRole("button", SEGUIR)).toBeInTheDocument();
});
