/** El primer día: de un NIF a una empresa creada, con lo que ha ganado y con su gente (CU-53). */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { dejarNif } from "@/components/onboarding/nif-de-entrada";
import { type Organization, useActiveOrganizationId, useOrganizations } from "@/hooks/use-organization";
import { useOrganizationStore } from "@/lib/organization-store";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/analytics", async (original) => ({
  ...(await original<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/auth", async (original) => ({
  ...(await original<typeof import("@/lib/auth")>()),
  useSession: () => ({ user: { user_id: 1, display_name: "Noa Ruiz", email: "noa@acme.es" } }),
}));

import { registrarEvento } from "@/lib/analytics";
import { irA } from "@/test/navegacion-superficial";
import { DEL_CCN, propuesta } from "../../../__tests__/propuesta";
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
const PROPUESTA = "GET /api/v1/me/profile/propuesta";
const DISPONIBLES = ["SAP", "ORACLE", "CIBERSEGURIDAD"];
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
const casilla = (name: string | RegExp) => screen.findByRole("checkbox", { name });
const titular = (name: string | RegExp) => screen.findByRole("heading", { level: 2, name });
const creadas = () => escrituras(fetchMock).filter(([, url]) => url === "/api/v1/organizations");

beforeEach(() => {
  irA("/equipo?tab=organizacion");
  onPersonas.mockClear();
  vi.mocked(registrarEvento).mockClear();
  organizaciones = [PERSONAL];
  useOrganizationStore.setState({ activeOrganizationId: 1, ultimaPorDefecto: undefined });
  api = {
    [PROPUESTA]: propuesta(),
    "GET /api/v1/organizations/1/settings": { organization_id: 1, tecnologias_disponibles: DISPONIBLES },
    [`GET ${NUEVA}/alcance`]: { ...ALCANCE, tecnologias: [], opciones: [], papeles: [], documentos: [] },
    [`GET ${NUEVA}/settings`]: { organization_id: 9, tecnologias: [], cpvs: [], ccaas: [] },
    [`PUT ${NUEVA}/settings`]: {},
    [`GET ${NUEVA}/nifs`]: { organization_id: 9, nifs: [] },
    [`PUT ${NUEVA}/nifs`]: {},
    [`GET ${NUEVA}/capabilities`]: { organization_id: 9 },
    [`PUT ${NUEVA}/capabilities`]: {},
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

    expect(pedidas(fetchMock, "/propuesta")).toEqual([`${PROPUESTA}?nif=${NIF}`]);
    expect((await titular(/^¿Es esta tu empresa\?/)).textContent.replace(/\s/g, " ")).toContain(
      "Has ganado 3 contratos de tecnología: 3 M €.",
    );
    expect(screen.getByRole("heading", { level: 3, name: "ACME SERVICIOS SL" })).toBeInTheDocument();
    expect(screen.getByText("2 contratos")).toBeInTheDocument();
    // Nada se crea hasta que se confirma.
    expect(escrituras(fetchMock)).toEqual([]);

    await escribir("Así se llamará tu equipo", "Acme");
    await pulsar("Sí, es mi empresa");
    await titular("Tu equipo está creado. ¿Con quién trabajas?");
    expect(escrituras(fetchMock)).toEqual([
      ["POST", "/api/v1/organizations", { name: "Acme" }],
      ["PUT", `${NUEVA}/settings`, { tecnologias: ["SAP", "ORACLE"], datos_licitador: { pyme: true } }],
      ["PUT", `${NUEVA}/nifs`, { nifs: [{ nif: NIF, razon_social: "ACME SERVICIOS SL", principal: true }] }],
      ["PUT", `${NUEVA}/capabilities`, expect.objectContaining({ referencias: propuesta().referencias })],
    ]);
    // El paso nuevo se lleva el foco: el botón pulsado ya no está.
    await waitFor(() => expect(document.activeElement).toHaveAttribute("id", "nueva-organizacion"));
  });

  it("enseña lo que va a guardar y guarda lo que queda marcado", async () => {
    pintar();
    await buscar();
    expect(await casilla("SAP · 2 contratos")).toBeChecked();
    expect(await casilla("Solo Madrid")).not.toBeChecked();
    expect(await casilla(/^Solo desde 40\.000/)).not.toBeChecked();
    expect(await casilla("2 contratos como referencias")).toBeChecked();
    expect(await casilla("Pyme")).toBeChecked();

    fireEvent.click(await casilla("Oracle · 1 contrato"));
    fireEvent.click(await casilla("Solo Madrid"));
    fireEvent.click(await casilla("2 contratos como referencias"));
    await pulsar("Sí, es mi empresa");
    await titular(/^Tu equipo está creado/);
    expect(escrituras(fetchMock).slice(1)).toEqual([
      ["PUT", `${NUEVA}/settings`, { tecnologias: ["SAP"], ccaas: ["Madrid"], datos_licitador: { pyme: true } }],
      ["PUT", `${NUEVA}/nifs`, expect.anything()],
    ]);
  });

  it("volver a marcar una tecnología no la manda al final: las cinco primeras son las que se ven primero", async () => {
    pintar();
    await buscar();
    fireEvent.click(await casilla("SAP · 2 contratos"));
    fireEvent.click(await casilla("SAP · 2 contratos"));
    await pulsar("Sí, es mi empresa");
    await titular(/^Tu equipo está creado/);
    expect(escrituras(fetchMock)[1][2]).toMatchObject({ tecnologias: ["SAP", "ORACLE"] });
  });

  it("las referencias se pueden ver antes de confirmar", async () => {
    pintar();
    await buscar();
    const lista = (await screen.findByText("Ver cuáles")).closest("details")!;
    const filas = within(lista).getAllByRole("listitem", { hidden: true });
    expect(filas.map(({ textContent }) => textContent.replace(/\s/g, " "))).toEqual([
      "SESCAM, 2026 2.000.000 €",
      "AEAT, 2025 sin importe",
    ]);
  });

  it("reconocida sin contratos de tecnología: elige qué vende y no salen los demás apartados", async () => {
    api[PROPUESTA] = propuesta({
      contratos: 0,
      importe_adjudicado: 0,
      tecnologias: [],
      comunidades: [],
      importe_min: null,
      es_pyme: null,
      referencias: [],
    });
    pintar();
    await buscar();
    await titular("¿Es esta tu empresa? No vemos contratos tuyos de tecnología.");
    await casilla("SAP");
    expect(screen.getAllByRole("checkbox").filter((una) => una.ariaChecked === "true")).toEqual([]);
    expect(screen.getAllByRole("checkbox")).toHaveLength(DISPONIBLES.length);
    const apartados = [...document.querySelectorAll("legend")].map(({ textContent }) => textContent);
    expect(apartados).toEqual(["Qué vendes"]);
  });

  it("ofrece el ENS y el domicilio, dice que salen del CCN y enlaza al registro", async () => {
    api[PROPUESTA] = propuesta(DEL_CCN);
    pintar();
    await buscar();
    expect(await casilla("ENS, categoría media, hasta el 17 dic 2028")).toBeChecked();
    expect(await casilla("CALLE SOL, 1, GRANADA")).toBeChecked();
    const enlaces = screen.getAllByRole("link", { name: /^Registro del CCN/ });
    expect(enlaces).toHaveLength(2);
    expect(enlaces[0]).toHaveAttribute("href", "https://gobernanza.ccn-cert.cni.es/certificados");

    await pulsar("Sí, es mi empresa");
    await titular(/^Tu equipo está creado/);
    const escrito = new Map(escrituras(fetchMock).map(([, url, cuerpo]) => [url, cuerpo]));
    expect(escrito.get(`${NUEVA}/settings`)).toMatchObject({
      datos_licitador: { pyme: true, domicilio: DEL_CCN.domicilio },
    });
    expect(escrito.get(`${NUEVA}/capabilities`)).toMatchObject({
      certificaciones: DEL_CCN.certificaciones,
      referencias: propuesta().referencias,
    });
  });

  it("con ENS y sin contratos, la misma pantalla con lo que haya", async () => {
    api[PROPUESTA] = propuesta({
      ...DEL_CCN,
      contratos: 0,
      importe_adjudicado: 0,
      tecnologias: [],
      comunidades: [],
      importe_min: null,
      es_pyme: null,
      referencias: [],
    });
    pintar();
    await buscar();
    await titular("¿Es esta tu empresa? Está en el registro del CCN.");
    await casilla("SAP");
    const apartados = [...document.querySelectorAll("legend")].map(({ textContent }) => textContent);
    expect(apartados).toEqual(["Qué vendes", "Qué acreditas", "Tus datos"]);

    fireEvent.click(await casilla("CALLE SOL, 1, GRANADA"));
    await pulsar("Lo elijo luego");
    await titular(/^Tu equipo está creado/);
    expect(escrituras(fetchMock).map(([, url]) => url)).toEqual([
      "/api/v1/organizations",
      `${NUEVA}/nifs`,
      `${NUEVA}/capabilities`,
    ]);
    expect(registrarEvento).toHaveBeenCalledWith("perfil_configurado", expect.objectContaining({ alta: "ccn" }));
  });

  it("uno que no cuadra no se busca", async () => {
    pintar();
    await buscar("B12345675");
    expect(await screen.findByText("Ese NIF no cuadra. Revisa que esté entero.")).toBeInTheDocument();
    expect(pedidas(fetchMock, "/propuesta")).toEqual([]);
  });

  it("si la búsqueda falla lo dice, y se puede repetir", async () => {
    api[PROPUESTA] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    expect(await screen.findByText("No se pudo buscar. Inténtalo otra vez.")).toBeInTheDocument();
    api[PROPUESTA] = propuesta();
    await pulsar("Buscar");
    await titular(/^¿Es esta tu empresa\?/);
  });

  it("si la búsqueda falla y se sigue, ni dice que no hay contratos ni lo cuenta como tal", async () => {
    api[PROPUESTA] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    await screen.findByText("No se pudo buscar. Inténtalo otra vez.");
    await pulsar("Seguir solo con el nombre");
    await titular("¿Cómo se llama tu empresa? No se pudo buscar tu NIF.");
    await escribir("Nombre de tu empresa", "Acme");
    await pulsar("Lo elijo luego");
    await titular(/^Tu equipo está creado/);
    const [[, contada]] = vi.mocked(registrarEvento).mock.calls;
    expect(contada).toEqual({ primera_vez: "si", nivel: "organizacion", alta_desde: "equipo" });
  });

  it("«No es» vuelve al NIF escrito, para corregirlo", async () => {
    pintar();
    await buscar();
    await pulsar("No es");
    await titular(/^¿Cuál es el NIF/);
    expect(screen.getByLabelText("NIF")).toHaveValue(NIF);
  });

  it("sin reconocer pide el nombre y qué vende, y el NIF se guarda igual", async () => {
    api[PROPUESTA] = respuesta(404, { detail: "Empresa no encontrada" });
    pintar();
    await buscar();
    await titular("¿Cómo se llama tu empresa? Con ese NIF no vemos contratos ganados.");
    await escribir("Nombre de tu empresa", " Acme ");
    fireEvent.click(await casilla("SAP"));
    expect(screen.getByText("Cada mañana, un correo con lo nuevo de esto.")).toBeInTheDocument();
    await pulsar("Crear mi equipo");
    await titular(/^Tu equipo está creado/);
    expect(escrituras(fetchMock)).toEqual([
      ["POST", "/api/v1/organizations", { name: "Acme" }],
      ["PUT", `${NUEVA}/settings`, { tecnologias: ["SAP"] }],
      ["PUT", `${NUEVA}/nifs`, { nifs: [{ nif: NIF, razon_social: "Acme", principal: true }] }],
    ]);
  });

  it("si la lista de tecnologías falla lo dice, y se puede seguir sin elegir", async () => {
    api[PROPUESTA] = respuesta(404, {});
    api["GET /api/v1/organizations/1/settings"] = respuesta(500, {});
    pintar();
    await buscar();
    expect(await screen.findByText("No se pudo cargar la lista de tecnologías")).toBeInTheDocument();
    await escribir("Nombre de tu empresa", "Acme");
    await pulsar("Crear mi equipo");
    await titular(/^Tu equipo está creado/);
  });
});

it("sin dar el NIF pide al menos una tecnología, y no supone que no haya ganado nada", async () => {
  pintar();
  await pulsar("Seguir solo con el nombre");
  await titular("¿Cómo se llama tu empresa? El NIF lo puedes añadir luego.");
  await escribir("Nombre de tu empresa", "Acme");
  const sap = await casilla("SAP");
  const crear = screen.getByRole("button", { name: "Crear mi equipo" });
  expect(crear).toBeDisabled();
  expect(screen.getByText(/^Marca al menos una/)).toBeInTheDocument();

  fireEvent.click(sap);
  expect(screen.queryByRole("button", { name: "Lo elijo luego" })).not.toBeInTheDocument();
  fireEvent.click(crear);
  await titular(/^Tu equipo está creado/);
  expect(escrituras(fetchMock)).toEqual([
    ["POST", "/api/v1/organizations", { name: "Acme" }],
    ["PUT", `${NUEVA}/settings`, { tecnologias: ["SAP"] }],
  ]);
});

it("«Lo elijo luego» la crea solo con el nombre, y sin nombre no", async () => {
  pintar();
  await pulsar("Seguir solo con el nombre");
  await casilla("SAP");
  expect(screen.getByRole("button", { name: "Lo elijo luego" })).toBeDisabled();
  await escribir("Nombre de tu empresa", "Acme");
  await pulsar("Lo elijo luego");
  await titular(/^Tu equipo está creado/);
  expect(escrituras(fetchMock)).toEqual([["POST", "/api/v1/organizations", { name: "Acme" }]]);
});

describe("si algo falla", () => {
  it("la lista general no hace falta con lo que traen sus contratos: se sigue pidiendo marcar una", async () => {
    api["GET /api/v1/organizations/1/settings"] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    fireEvent.click(await casilla("SAP · 2 contratos"));
    fireEvent.click(await casilla("Oracle · 1 contrato"));
    await waitFor(() => expect(pedidas(fetchMock, "/organizations/1/settings").length).toBeGreaterThan(0));
    expect(await screen.findByRole("button", { name: "Lo elijo luego" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Sí, es mi empresa" })).toBeDisabled();
  });

  it("al crearla no se pierde lo escrito", async () => {
    api["POST /api/v1/organizations"] = respuesta(500, { detail: "fallo" });
    pintar();
    await pulsar("Seguir solo con el nombre");
    await escribir("Nombre de tu empresa", "Acme");
    fireEvent.click(await casilla("SAP"));
    await pulsar("Crear mi equipo");
    await waitFor(() => expect(screen.getByRole("button", { name: "Crear mi equipo" })).toBeEnabled());
    expect(await casilla("SAP")).toBeChecked();
    expect(screen.getByLabelText("Nombre de tu empresa")).toHaveValue("Acme");
  });

  it("al guardar lo suyo se reintenta lo que quedó marcado, sin crear otra", async () => {
    api[`PUT ${NUEVA}/settings`] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    fireEvent.click(await casilla("Oracle · 1 contrato"));
    await pulsar("Sí, es mi empresa");
    expect(await screen.findByRole("alert")).toHaveTextContent("no se pudo guardar todo lo de tu empresa");

    api[`PUT ${NUEVA}/settings`] = {};
    await pulsar("Intentarlo otra vez");
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    expect(creadas()).toHaveLength(1);
    const ajustes = escrituras(fetchMock).filter(([, url]) => url === `${NUEVA}/settings`);
    expect(ajustes.at(-1)?.[2]).toEqual({ tecnologias: ["SAP"], datos_licitador: { pyme: true } });
  });
});

describe("con quién trabajas", () => {
  const crear = async () => {
    pintar();
    await pulsar("Seguir solo con el nombre");
    await escribir("Nombre de tu empresa", "Acme");
    await pulsar("Lo elijo luego");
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
    await pulsar(/^Completa lo que falta/);
    await waitFor(() => expect(document.getElementById("nueva-organizacion")).not.toBeInTheDocument());
  });
});

describe("con el NIF que se dejó en Resumen", () => {
  it("busca sola, una vez, y cuenta que empezó allí", async () => {
    dejarNif(NIF);
    render(
      <React.StrictMode>
        <Pantalla />
      </React.StrictMode>,
      { wrapper: conProveedores() },
    );
    await titular(/^¿Es esta tu empresa\?/);
    expect(pedidas(fetchMock, "propuesta")).toEqual([`${PROPUESTA}?nif=${NIF}`]);
    await pulsar("Sí, es mi empresa");
    await titular(/¿Con quién trabajas\?/);
    expect(registrarEvento).toHaveBeenCalledExactlyOnceWith(
      "perfil_configurado",
      expect.objectContaining({ alta_desde: "resumen" }),
    );
  });

  it("volver a entrar empieza de cero", async () => {
    dejarNif(NIF);
    const { unmount } = pintar();
    await titular(/^¿Es esta tu empresa\?/);
    unmount();
    pintar();
    expect(await screen.findByLabelText("NIF")).toHaveValue("");
  });
});

describe("por dónde se sigue", () => {
  it("lo primero es ver lo que encaja, en el Radar", async () => {
    pintar();
    await buscar();
    await pulsar("Sí, es mi empresa");
    await pulsar("Ahora no");
    expect(await screen.findByRole("link", { name: /^Mira las licitaciones que encajan/ })).toHaveAttribute(
      "href",
      "/radar",
    );
    expect(screen.queryByRole("button", { name: /^Elige qué vendes/ })).not.toBeInTheDocument();
  });

  it("sin tecnologías no promete nada: lo primero es elegirlas", async () => {
    pintar();
    await buscar();
    fireEvent.click(await casilla("SAP · 2 contratos"));
    fireEvent.click(await casilla("Oracle · 1 contrato"));
    await pulsar("Lo elijo luego");
    await pulsar("Ahora no");
    await pulsar(/^Elige qué vendes/);
    expect(window.location.hash).toBe("#tecnologias");
    await waitFor(() => expect(document.getElementById("nueva-organizacion")).not.toBeInTheDocument());
    expect(screen.queryByRole("link", { name: /^Mira las licitaciones/ })).not.toBeInTheDocument();
  });

  it.each(["settings", "nifs"])("si no se guardó todo (%s), ni lo promete ni lo pide: se reintenta", async (falla) => {
    api[`PUT ${NUEVA}/${falla}`] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    await pulsar("Sí, es mi empresa");
    await pulsar("Ahora no");
    await screen.findByRole("button", { name: /^Completa lo que falta/ });
    expect(screen.queryByRole("link", { name: /^Mira las licitaciones/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Elige qué vendes/ })).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("no se pudo guardar todo lo de tu empresa");

    api[`PUT ${NUEVA}/${falla}`] = {};
    await pulsar("Intentarlo otra vez");
    expect(await screen.findByRole("link", { name: /^Mira las licitaciones/ })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("cada alta se cuenta", () => {
  const contadas = () => vi.mocked(registrarEvento).mock.calls;

  it("una vez, sin el NIF, aunque haya que reintentar el guardado", async () => {
    api[`PUT ${NUEVA}/nifs`] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    await pulsar("Sí, es mi empresa");
    await screen.findByRole("alert");
    api[`PUT ${NUEVA}/nifs`] = {};
    await pulsar("Intentarlo otra vez");
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    expect(contadas()).toEqual([
      ["perfil_configurado", { primera_vez: "si", nivel: "organizacion", alta: "contratos", alta_desde: "equipo" }],
    ]);
  });

  it("no, si no llegó a crearse", async () => {
    api["POST /api/v1/organizations"] = respuesta(500, { detail: "fallo" });
    pintar();
    await buscar();
    await pulsar("Sí, es mi empresa");
    await waitFor(() => expect(screen.getByRole("button", { name: "Sí, es mi empresa" })).toBeEnabled());
    expect(contadas()).toEqual([]);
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
    await pulsar("Seguir solo con el nombre");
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
