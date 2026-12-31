/** El primer día: de un NIF a una empresa creada, con lo que ha ganado y con su gente (CU-53). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { type Organization, useActiveOrganizationId, useOrganizations } from "@/hooks/use-organization";
import { useOrganizationStore } from "@/lib/organization-store";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/auth", async (original) => ({
  ...(await original<typeof import("@/lib/auth")>()),
  useSession: () => ({ user: { user_id: 1, display_name: "Noa Ruiz", email: "noa@acme.es" } }),
}));

import { irA } from "@/test/navegacion-superficial";
import { EmpresaView } from "../../empresa/empresa-view";

const NIF = "B12345674"; // pragma: allowlist secret
const org = (id: number, name: string, is_personal = false): Organization => ({
  id,
  name,
  role: "owner",
  is_personal,
  created_at: "2026-01-01",
});
const PERSONAL = org(1, "Noa Ruiz", true);
const OTRA = org(3, "Otra SL");
const NUEVA = "/api/v1/organizations/9";
const contrato = (licitacion_id: string, importe_adjudicado: number | null, tecnologia = "SAP") => ({
  licitacion_id,
  organo_contratacion: `Órgano ${licitacion_id}`,
  fecha_adjudicacion: null,
  importe_adjudicado,
  tecnologia,
  cpv: "72000000",
  ccaa: "Madrid",
});
const ALCANCE = {
  organization_id: 9,
  declarada: false,
  total: 0,
  cumple: 0,
  sin_leer: 0,
  por_comprobar: 0,
  truncado: false,
};

let organizaciones: Organization[];
let api: Record<string, unknown>;
let fetchMock: ReturnType<typeof servir>;
const onPersonas = vi.fn();

/** Como la página: la vista sigue a la organización activa, que cambia al crear la nueva. */
function Pantalla() {
  const activa = useActiveOrganizationId();
  const organizacion = useOrganizations().data?.find(({ id }) => id === activa);
  return organizacion ? <EmpresaView organizacion={organizacion} canManage onPersonas={onPersonas} /> : null;
}
const pintar = () => render(<Pantalla />, { wrapper: conProveedores() });
const alta = () => screen.findByRole("group", { name: /./ });
const pulsar = async (name: string | RegExp) => {
  const boton = await screen.findByRole("button", { name });
  await waitFor(() => expect(boton).toBeEnabled());
  fireEvent.click(boton);
};
const escribir = async (rotulo: string, value: string) =>
  fireEvent.change(await screen.findByLabelText(rotulo), { target: { value } });
const buscar = async (nif = NIF) => {
  await escribir("NIF", nif);
  await pulsar("Buscar");
};
const titular = (name: string | RegExp) => screen.findByRole("heading", { level: 2, name });
const creadas = () => escrituras(fetchMock).filter(([, url]) => url === "/api/v1/organizations");

beforeEach(() => {
  irA("/equipo?tab=organizacion");
  onPersonas.mockClear();
  organizaciones = [PERSONAL];
  useOrganizationStore.setState({ activeOrganizationId: 1, ultimaPorDefecto: undefined });
  api = {
    "GET /api/v1/empresas": {
      items: [
        {
          empresa_id: 4,
          nombre_canonico: "ACME SERVICIOS SL",
          nif_canonico: NIF,
          n_adjudicaciones: 3,
          importe_total: 3e6,
        },
      ],
      total: 1,
    },
    "GET /api/v1/competitive/empresas/4/adjudicaciones": {
      items: [contrato("A", 2e6), contrato("B", 1e6), contrato("C", null, "ORACLE")],
      total: 3,
    },
    [`GET ${NUEVA}/alcance`]: { ...ALCANCE, tecnologias: [], opciones: [], papeles: [], documentos: [] },
    [`GET ${NUEVA}/settings`]: { organization_id: 9, tecnologias: [], cpvs: [], ccaas: [] },
    [`PUT ${NUEVA}/settings`]: {},
    [`GET ${NUEVA}/nifs`]: { organization_id: 9, nifs: [] },
    [`PUT ${NUEVA}/nifs`]: {},
    "GET /api/v1/pursuits": { items: [], total: 3 },
  };
  fetchMock = servir((url, metodo, init) => {
    const peticion = `${metodo} ${url.split("?")[0]}`;
    if (peticion === "GET /api/v1/organizations") return organizaciones;
    if (peticion === "POST /api/v1/organizations" && !(peticion in api)) {
      const nueva = org(9, JSON.parse(String(init?.body)).name);
      organizaciones = [...organizaciones, nueva];
      return respuesta(201, nueva);
    }
    if (peticion in api) return api[peticion];
    // Lo de debajo y lo de la vista de Empresa, que aquí no se mira.
    if (metodo === "GET") return respuesta(404, { detail: "sin dato" });
    throw new Error(`petición inesperada: ${peticion}`);
  });
});
afterEach(() => irA("/equipo"));

describe("con el NIF", () => {
  it("aparecen el nombre y lo que ha ganado, y al confirmarla nace con ello", async () => {
    pintar();
    await titular("¿Cuál es el NIF de tu empresa? Con eso montamos casi todo.");
    await buscar("b-12.345.674");

    expect((await titular(/^¿Es esta tu empresa\?/)).textContent.replace(/\s/g, " ")).toContain(
      "Has ganado 3 contratos: 3 M €.",
    );
    expect(screen.getByRole("heading", { level: 3, name: "ACME SERVICIOS SL" })).toBeInTheDocument();
    expect(await screen.findByText("Órgano A")).toBeInTheDocument();
    // El titular cuenta 3; la lista, los de tecnología, y lo dice.
    expect(screen.getByRole("heading", { level: 4, name: "Lo que ha ganado en tecnología" })).toBeInTheDocument();
    expect(screen.getByText("sin importe")).toBeInTheDocument();
    expect(screen.getByText("2 contratos")).toBeInTheDocument();
    // Nada se crea hasta que se confirma.
    expect(escrituras(fetchMock)).toEqual([]);

    await escribir("Así se llamará tu equipo", "Acme");
    await pulsar("Sí, es mi empresa");
    await titular("Tu equipo está creado. ¿Con quién trabajas?");
    expect(escrituras(fetchMock)).toEqual([
      ["POST", "/api/v1/organizations", { name: "Acme" }],
      ["PUT", `${NUEVA}/settings`, expect.objectContaining({ tecnologias: ["SAP", "ORACLE"], ccaas: ["Madrid"] })],
      ["PUT", `${NUEVA}/nifs`, { nifs: [{ nif: NIF, razon_social: "ACME SERVICIOS SL", principal: true }] }],
    ]);
    // El paso nuevo se lleva el foco: el botón pulsado ya no está.
    await waitFor(() => expect(document.activeElement).toHaveAttribute("id", "nueva-organizacion"));
  });

  it("no deja crearla hasta tener sus contratos, y si no se pueden leer se sigue sin ellos", async () => {
    pintar();
    await buscar();
    await screen.findByText("Órgano A");
    await pulsar("No es");

    // La segunda que se mira: mientras llegan los suyos no valen los de la anterior.
    const otra = { empresa_id: 5, nombre_canonico: "OTRA", nif_canonico: "A28015865", n_adjudicaciones: 9 }; // pragma: allowlist secret
    let fallar = (_: unknown) => {};
    api["GET /api/v1/empresas"] = { items: [otra], total: 1 };
    api["GET /api/v1/competitive/empresas/5/adjudicaciones"] = new Promise((resolver) => (fallar = resolver));
    await buscar(otra.nif_canonico);
    expect(await screen.findByRole("heading", { level: 3, name: "OTRA" })).toBeInTheDocument();
    const confirmar = screen.getByRole("button", { name: "Sí, es mi empresa" });
    expect(confirmar).toBeDisabled();
    fallar(respuesta(500, { detail: "fallo" }));
    expect(await screen.findByText("No se pudieron cargar sus contratos")).toBeInTheDocument();
    expect(confirmar).toBeEnabled();
  });

  it("uno que no cuadra no se busca", async () => {
    pintar();
    await buscar("B12345675");
    expect(await screen.findByText("Ese NIF no cuadra. Revisa que esté entero.")).toBeInTheDocument();
    expect(pedidas(fetchMock, "/empresas?")).toEqual([]);
  });

  it("si la búsqueda falla lo dice, y se puede repetir", async () => {
    const datos = api["GET /api/v1/empresas"];
    api["GET /api/v1/empresas"] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    expect(await screen.findByText("No se pudo buscar. Inténtalo otra vez.")).toBeInTheDocument();
    api["GET /api/v1/empresas"] = datos;
    await pulsar("Buscar");
    await titular(/^¿Es esta tu empresa\?/);
  });

  it("«No es» vuelve al NIF escrito, para corregirlo", async () => {
    pintar();
    await buscar();
    await pulsar("No es");
    await titular(/^¿Cuál es el NIF/);
    expect(screen.getByLabelText("NIF")).toHaveValue(NIF);
  });

  it("sin contratos con ese NIF pide el nombre, y el NIF se guarda igual", async () => {
    // El buscador también encuentra por nombre: otra empresa no es esta.
    api["GET /api/v1/empresas"] = {
      items: [{ empresa_id: 5, nombre_canonico: "OTRA", nif_canonico: "A28015865", n_adjudicaciones: 9 }], // pragma: allowlist secret
      total: 1,
    };
    pintar();
    await buscar();
    await titular("¿Cómo se llama tu empresa? Con ese NIF no vemos contratos ganados.");
    await escribir("Nombre de tu empresa", " Acme ");
    await pulsar("Crear mi equipo");
    await titular(/^Tu equipo está creado/);
    expect(escrituras(fetchMock)).toEqual([
      ["POST", "/api/v1/organizations", { name: "Acme" }],
      ["PUT", `${NUEVA}/nifs`, { nifs: [{ nif: NIF, razon_social: "Acme", principal: true }] }],
    ]);
  });
});

it("sin contratos ganados basta el nombre", async () => {
  pintar();
  await pulsar("Aún no hemos ganado ninguno");
  await escribir("Nombre de tu empresa", "Acme");
  await pulsar("Crear mi equipo");
  await titular(/^Tu equipo está creado/);
  expect(escrituras(fetchMock)).toEqual([["POST", "/api/v1/organizations", { name: "Acme" }]]);
});

describe("si algo falla", () => {
  it("al crearla no se pierde lo escrito", async () => {
    api["POST /api/v1/organizations"] = respuesta(500, { detail: "fallo" });
    pintar();
    await pulsar("Aún no hemos ganado ninguno");
    await escribir("Nombre de tu empresa", "Acme");
    await pulsar("Crear mi equipo");
    await waitFor(() => expect(screen.getByRole("button", { name: "Crear mi equipo" })).toBeEnabled());
    expect(screen.getByLabelText("Nombre de tu empresa")).toHaveValue("Acme");
  });

  it("al guardar lo suyo se reintenta eso, sin crear otra", async () => {
    api[`PUT ${NUEVA}/nifs`] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    await pulsar("Sí, es mi empresa");
    expect(await screen.findByRole("alert")).toHaveTextContent("no se pudo guardar lo que ha ganado tu empresa");

    api[`PUT ${NUEVA}/nifs`] = {};
    await pulsar("Intentarlo otra vez");
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    expect(creadas()).toHaveLength(1);
  });
});

describe("con quién trabajas", () => {
  const crear = async () => {
    pintar();
    await pulsar("Aún no hemos ganado ninguno");
    await escribir("Nombre de tu empresa", "Acme");
    await pulsar("Crear mi equipo");
  };

  it("invita a varias personas, y la que falla se queda para corregirla", async () => {
    const contesta = vi
      .fn()
      .mockReturnValueOnce(respuesta(201, { id: 5 }))
      .mockReturnValueOnce(respuesta(409, { detail: "Ya está invitada." }))
      .mockReturnValueOnce(respuesta(201, { user_id: 8 }));
    Object.defineProperty(api, `POST ${NUEVA}/members`, { get: contesta, enumerable: true });
    await crear();
    await escribir("Correos de tu equipo", "ana@acme.es, luis@acme.es");
    await pulsar("Invitar a 2");

    expect(await screen.findByRole("alert")).toHaveTextContent("luis@acme.es: Ya está invitada.");
    expect(screen.getByLabelText("Correos de tu equipo")).toHaveValue("luis@acme.es");
    await escribir("Correos de tu equipo", "eva@acme.es");
    await pulsar("Invitar");

    await titular("Tu equipo ya está en marcha. Falta que acepte 1 persona.");
    expect(
      screen.getByText("Invitación enviada a ana@acme.es. eva@acme.es ya tenía cuenta: está en el equipo."),
    ).toBeInTheDocument();
    const equipo = screen.getAllByRole("listitem").map((persona) => persona.textContent);
    expect(equipo).toEqual(["NNoa", "Eeva@acme.es", "Aana@acme.es"]);
    await pulsar(/^Mira a tu equipo/);
    expect(onPersonas).toHaveBeenCalled();
  });

  it("si un correo no sale lo dice al acabar, aunque otro se corrigiera después", async () => {
    const contesta = vi
      .fn()
      .mockReturnValueOnce(respuesta(201, { id: 5, email_sent: false }))
      .mockReturnValueOnce(respuesta(409, { detail: "Ya está invitada." }))
      .mockReturnValueOnce(respuesta(201, { id: 6, email_sent: true }));
    Object.defineProperty(api, `POST ${NUEVA}/members`, { get: contesta, enumerable: true });
    await crear();
    await escribir("Correos de tu equipo", "ana@acme.es, luis@acme.es");
    await pulsar("Invitar a 2");
    await escribir("Correos de tu equipo", "eva@acme.es");
    await pulsar("Invitar");

    expect(
      await screen.findByText(
        /^Invitación enviada a eva@acme\.es\. .*no salió para ana@acme\.es.*«Reenviar» en su ficha/,
      ),
    ).toBeInTheDocument();
  });

  it("si se invita otra vez a quien no le salió el correo, cuenta una vez y con lo último", async () => {
    const contesta = vi
      .fn()
      .mockReturnValueOnce(respuesta(201, { id: 5, email_sent: false }))
      .mockReturnValueOnce(respuesta(409, { detail: "Ya está invitada." }))
      .mockReturnValueOnce(respuesta(201, { id: 6, email_sent: true }));
    Object.defineProperty(api, `POST ${NUEVA}/members`, { get: contesta, enumerable: true });
    await crear();
    await escribir("Correos de tu equipo", "ana@acme.es, luis@acme.es");
    await pulsar("Invitar a 2");
    await escribir("Correos de tu equipo", "ana@acme.es");
    await pulsar("Invitar");

    await titular("Tu equipo ya está en marcha. Falta que acepte 1 persona.");
    expect(screen.getByText("Invitación enviada a ana@acme.es.")).toBeInTheDocument();
  });

  it("el correo propio, pegado con los demás, no se invita", async () => {
    api[`POST ${NUEVA}/members`] = respuesta(201, { id: 5 });
    await crear();
    await escribir("Correos de tu equipo", "Noa@acme.es, ana@acme.es");
    await pulsar("Invitar");
    await titular("Tu equipo ya está en marcha. Falta que acepte 1 persona.");
    expect(escrituras(fetchMock).at(-1)).toEqual([
      "POST",
      `${NUEVA}/members`,
      { email: "ana@acme.es", role: "member" },
    ]);
    expect(escrituras(fetchMock).filter(([, url]) => url.endsWith("/members"))).toHaveLength(1);
  });

  it("se puede dejar para luego, y se sigue en Empresa", async () => {
    await crear();
    await pulsar("Ahora no");
    await titular("Tu equipo ya está en marcha. Invita a alguien cuando quieras.");
    await pulsar(/^Suma tus papeles/);
    await waitFor(() => expect(document.getElementById("nueva-organizacion")).not.toBeInTheDocument());
  });
});

describe("con otra organización", () => {
  beforeEach(() => {
    organizaciones = [PERSONAL, OTRA];
    useOrganizationStore.setState({ activeOrganizationId: 3 });
    irA("/equipo?tab=organizacion#nueva-organizacion");
  });

  it("se puede volver a ella sin crear nada", async () => {
    pintar();
    await alta();
    await pulsar("Volver a Otra SL");
    await waitFor(() => expect(document.getElementById("nueva-organizacion")).not.toBeInTheDocument());
    expect(window.location.hash).toBe("");
  });

  it("creada ya, elegir otra en el selector sale del alta", async () => {
    pintar();
    await pulsar("Aún no hemos ganado ninguno");
    await escribir("Nombre de tu empresa", "Acme");
    await pulsar("Crear mi equipo");
    const grupo = await screen.findByRole("group", { name: /^Tu equipo está creado/ });
    expect(within(grupo).queryByRole("button", { name: /^Volver/ })).not.toBeInTheDocument();

    useOrganizationStore.getState().setActiveOrganizationId(3);
    await waitFor(() => expect(document.getElementById("nueva-organizacion")).not.toBeInTheDocument());
  });

  it("volver al espacio personal mientras se guarda lo suyo empieza de cero", async () => {
    let acabar = (_: unknown) => {};
    api[`PUT ${NUEVA}/nifs`] = new Promise((resolver) => (acabar = resolver));
    pintar();
    await buscar();
    await pulsar("Sí, es mi empresa");
    await waitFor(() => expect(pedidas(fetchMock)).toContain(`PUT ${NUEVA}/nifs`));

    useOrganizationStore.getState().setActiveOrganizationId(1);
    await titular(/^¿Cuál es el NIF/);
    acabar({});
    await waitFor(() => expect(screen.getByRole("button", { name: "Buscar" })).toBeInTheDocument());
    expect(screen.queryByLabelText("Correos de tu equipo")).not.toBeInTheDocument();
  });
});
