/** Equipo › Personas: quién ve qué, y qué viaja al cambiar un rol, quitar a alguien, deshacerlo e invitar (CU-12). */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Organization } from "@/hooks/use-organization";
import { organizationKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: 1 }, isLoading: false }) }));

import { PersonasView } from "../personas-view";

const API = "/api/v1/organizations/7";
const ACME = { id: 7, name: "Acme", role: "owner", is_personal: false, created_at: "2026-01-01" } as Organization;
const miembro = (user_id: number, role: string, display_name: string, status = "active") => ({
  organization_id: 7,
  user_id,
  role,
  status,
  display_name,
  email: `${display_name.toLowerCase()}@ejemplo.es`,
  created_at: `2026-01-0${user_id}T10:00:00Z`,
  updated_at: "2026-06-15T10:00:00Z",
});
const EQUIPO = [
  miembro(1, "owner", "Irene"),
  miembro(2, "admin", "Marta"),
  { ...miembro(3, "member", "Pablo"), cargo: "Responsable de preventa" },
  miembro(4, "member", "Clara", "revoked"),
];
const NURIA = {
  id: 5,
  organization_id: 7,
  email: "nuria@ejemplo.es",
  role: "member",
  status: "expired",
  created_at: "2026-12-01T10:00:00Z",
  expires_at: "2026-12-08T10:00:00Z",
};
const PULSO = {
  ofertas: [
    {
      pursuit_id: 10,
      titulo: "Soporte SAP",
      organo: "Metro de Madrid",
      responsable_user_id: 3,
      tareas: [{ user_id: 3, tarea_ids: [71] }],
    },
  ],
  personas: [{ user_id: 3, ofertas: 1 }],
};

let api: Record<string, unknown>;
let fetchMock: ReturnType<typeof servir>;

function pintar(cambios: Partial<Organization> = {}, cliente = crearQueryClientDePrueba()) {
  const organizacion = { ...ACME, ...cambios };
  const onCrearOtra = vi.fn();
  const canManage = organizacion.role === "owner" || organizacion.role === "admin";
  render(<PersonasView organizacion={organizacion} canManage={canManage} onCrearOtra={onCrearOtra} />, {
    wrapper: conProveedores(cliente),
  });
  return { onCrearOtra };
}

const boton = (name: string | RegExp) => screen.findByRole("button", { name });
const elegir = async (nombre: RegExp) => fireEvent.click(await boton(nombre));
const ficha = () => within(screen.getByRole("region", { name: "Persona elegida" }));

beforeEach(() => {
  api = {
    [`GET ${API}/members`]: EQUIPO,
    [`GET ${API}/invitations`]: [NURIA],
    "GET /api/v1/pursuits/pulso": PULSO,
  };
  fetchMock = servir((url, metodo) => api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, {}));
});

describe("lo que ve cada rol", () => {
  it("quien gestiona cambia a los demás, pero no a quien tiene la propiedad", async () => {
    pintar();
    expect(await screen.findByText("Tu equipo: 3 personas.")).toBeInTheDocument();
    expect(await screen.findByText("Nuria aún no ha entrado.")).toBeInTheDocument();
    // De entrada, la cima: es quien mira y no se puede quitar.
    expect(ficha().getByText("Irene (tú)")).toBeInTheDocument();
    expect(ficha().queryByRole("button", { name: "Quitar del equipo" })).not.toBeInTheDocument();

    await elegir(/^Pablo/);
    expect(ficha().getByRole("button", { name: "Quitar del equipo" })).toBeEnabled();
    expect(ficha().getByText("Responsable de preventa")).toBeInTheDocument();
    expect(await ficha().findByText("Metro de Madrid")).toBeInTheDocument();
  });

  it("quien no gestiona lo mira sin poder tocar nada, y no pide las invitaciones", async () => {
    pintar({ role: "member" });
    await elegir(/^Marta/);

    expect(screen.queryByRole("button", { name: /Invitar|Quitar|Readmitir/ })).not.toBeInTheDocument();
    expect(ficha().queryByRole("button")).not.toBeInTheDocument();
    expect(pedidas(fetchMock, "/invitations")).toEqual([]);
  });

  it("la organización personal ofrece crear un equipo", async () => {
    api[`GET ${API}/members`] = [EQUIPO[0]];
    const { onCrearOtra } = pintar({ is_personal: true });
    await elegir(/Crear un equipo/);
    expect(onCrearOtra).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /^Invitar/ })).not.toBeInTheDocument();
  });

  it("un fallo al cargar no se lee como un equipo vacío, y se puede reintentar", async () => {
    api[`GET ${API}/members`] = respuesta(500, { detail: "caída" });
    pintar();
    expect(await screen.findByText("No se pudieron cargar los miembros")).toBeInTheDocument();
    expect(screen.queryByText(/personas\./)).not.toBeInTheDocument();
    api[`GET ${API}/members`] = EQUIPO;
    await elegir(/Reintentar/);
    expect(await screen.findByText("Tu equipo: 3 personas.")).toBeInTheDocument();
  });

  it("si no se pudieron cargar las invitaciones lo dice, sin esconder al equipo", async () => {
    api[`GET ${API}/invitations`] = respuesta(500, { detail: "caída" });
    pintar();
    expect(await screen.findByText(/No se pudieron cargar las invitaciones/)).toBeInTheDocument();
    expect(await screen.findByText("Tu equipo: 3 personas.")).toBeInTheDocument();
  });
});

describe("cambiar", () => {
  const cambio = (user_id: number, role: string, status = "active", mas = {}) => [
    "PUT",
    `${API}/members/${user_id}`,
    { user_id, role, status, ...mas },
  ];
  beforeEach(() => {
    api[`PUT ${API}/members/3`] = {};
    api[`PUT ${API}/members/4`] = {};
  });

  it("subir un escalón conserva el estado y se puede deshacer", async () => {
    pintar();
    await elegir(/^Pablo/);
    fireEvent.click(ficha().getByRole("button", { name: /^Administrador/ }));

    expect(await screen.findByText("Pablo pasa a administrador.")).toBeInTheDocument();
    await elegir(/Deshacer/);
    await waitFor(() => expect(escrituras(fetchMock)).toEqual([cambio(3, "admin"), cambio(3, "member")]));
  });

  it("bajar a alguien dice antes lo que se pierde, y se puede dejar como estaba", async () => {
    pintar();
    await elegir(/^Pablo/);
    fireEvent.click(ficha().getByRole("button", { name: /^Solo lectura/ }));
    const pregunta = within(screen.getByRole("group", { name: /^¿Bajas a Pablo a solo lectura\?/ }));
    expect(pregunta.getByRole("button", { name: "Cancelar" })).toHaveFocus();
    fireEvent.click(pregunta.getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByRole("group", { name: /^¿Bajas/ })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Persona elegida" })).toHaveFocus();
    expect(escrituras(fetchMock)).toEqual([]);

    fireEvent.click(ficha().getByRole("button", { name: /^Solo lectura/ }));
    await elegir(/^Cambiar$/);
    expect(await screen.findByText("Pablo pasa a solo lectura.")).toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([cambio(3, "viewer")]);
  });

  it("quien deja de administrar no tiene «Deshacer», y su rol se vuelve a pedir", async () => {
    api[`PUT ${API}/members/1`] = {};
    api[`GET ${API}/members`] = [miembro(1, "admin", "Irene"), miembro(2, "owner", "Marta")];
    const cliente = crearQueryClientDePrueba();
    cliente.setQueryData(organizationKeys.all, [ACME]);
    pintar({ role: "admin" }, cliente);
    await elegir(/^Irene/);
    fireEvent.click(ficha().getByRole("button", { name: /^Miembro/ }));
    await elegir(/^Cambiar$/);
    expect(await screen.findByText("Irene pasa a miembro.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deshacer" })).not.toBeInTheDocument();
    expect(cliente.getQueryState(organizationKeys.all)?.isInvalidated).toBe(true);
  });

  it("si la API lo rechaza no lo da por hecho", async () => {
    api[`PUT ${API}/members/3`] = respuesta(409, { detail: "No se puede" });
    pintar();
    await elegir(/^Pablo/);
    fireEvent.click(ficha().getByRole("button", { name: /^Administrador/ }));
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(screen.queryByText(/Pablo pasa a/)).not.toBeInTheDocument();
  });

  it("quitar a alguien pasa sus ofertas a quien se elija, y deshacer se las devuelve", async () => {
    pintar();
    await elegir(/^Pablo/);
    fireEvent.click(ficha().getByRole("button", { name: "Quitar del equipo" }));
    // El botón pulsado ya no está: el foco no se pierde.
    expect(screen.getByRole("region", { name: "Quitar a Pablo" })).toHaveFocus();
    const quien = await screen.findByRole("group", { name: "Quién sigue con Metro de Madrid" });
    fireEvent.click(within(quien).getByRole("button", { name: "Marta" }));
    await elegir(/Quitar a Pablo y pasar su oferta/);

    expect(await screen.findByText("Pablo ya no está. Lo suyo sigue con Marta.")).toBeInTheDocument();
    await elegir(/Deshacer/);
    const relevos = [{ pursuit_id: 10, con_user_id: 2, responsable: true, tarea_ids: [71] }];
    await waitFor(() =>
      expect(escrituras(fetchMock)).toEqual([
        cambio(3, "member", "revoked", { relevos }),
        cambio(3, "member", "active", { relevos }),
      ]),
    );
  });

  it("una oferta que llega con el relevo abierto también pasa a alguien", async () => {
    const cliente = crearQueryClientDePrueba();
    pintar({}, cliente);
    await elegir(/^Pablo/);
    fireEvent.click(ficha().getByRole("button", { name: "Quitar del equipo" }));
    await screen.findByRole("group", { name: "Quién sigue con Metro de Madrid" });

    const nueva = { pursuit_id: 11, titulo: "Backup", organo: "Osakidetza", responsable_user_id: 3, tareas: [] };
    api["GET /api/v1/pursuits/pulso"] = { ...PULSO, ofertas: [...PULSO.ofertas, nueva] };
    await act(() => cliente.invalidateQueries());
    await screen.findByRole("group", { name: "Quién sigue con Osakidetza" });
    await elegir(/Quitar a Pablo y pasar sus 2 ofertas/);
    await waitFor(() =>
      expect(escrituras(fetchMock)[0]?.[2]).toHaveProperty("relevos", [
        expect.objectContaining({ pursuit_id: 10 }),
        expect.objectContaining({ pursuit_id: 11, con_user_id: expect.any(Number) }),
      ]),
    );
  });

  it("lo que ya se propuso no cambia solo cuando cambia la carga del equipo", async () => {
    const cliente = crearQueryClientDePrueba();
    api["GET /api/v1/pursuits/pulso"] = {
      ...PULSO,
      personas: [
        { user_id: 1, ofertas: 4 },
        { user_id: 2, ofertas: 2 },
      ],
    };
    pintar({}, cliente);
    await elegir(/^Pablo/);
    fireEvent.click(ficha().getByRole("button", { name: "Quitar del equipo" }));
    const quien = await screen.findByRole("group", { name: "Quién sigue con Metro de Madrid" });
    expect(within(quien).getByRole("button", { name: "Marta" })).toHaveAttribute("aria-pressed", "true");

    api["GET /api/v1/pursuits/pulso"] = {
      ofertas: [{ ...PULSO.ofertas[0], titulo: "Soporte SAP", organo: "Metro, relicitado" }],
      personas: [
        { user_id: 1, ofertas: 0 },
        { user_id: 2, ofertas: 9 },
      ],
    };
    await act(() => cliente.invalidateQueries());
    const ahora = await screen.findByRole("group", { name: "Quién sigue con Metro, relicitado" });
    expect(within(ahora).getByRole("button", { name: "Marta" })).toHaveAttribute("aria-pressed", "true");
  });

  it("quien ya no está puede volver con el rol que tenía", async () => {
    pintar();
    await elegir(/Readmitir a Clara/);
    await waitFor(() => expect(escrituras(fetchMock)).toEqual([cambio(4, "member")]));
    expect(await screen.findByText("Clara vuelve a estar en el equipo.")).toBeInTheDocument();
  });
});

describe("invitar", () => {
  it("varias personas de una vez: cuenta quién entra y deja en el campo la que falla", async () => {
    fetchMock = servir((url, metodo, init) => {
      if (metodo !== "POST") return api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, {});
      const { email } = JSON.parse(String(init?.body));
      if (email === "mal@ejemplo.es") return respuesta(409, { detail: "Ya tiene una invitación" });
      return email === "ana@ejemplo.es" ? { id: 9 } : { user_id: 8, role: "member" };
    });
    pintar();
    await elegir(/^Invitar/);
    const campo = await screen.findByLabelText("Correos");
    expect(campo).toHaveFocus();
    // Marta ya está, y administra: invitarla otra vez la bajaría a miembro.
    fireEvent.change(campo, {
      target: { value: "ana@ejemplo.es, luis@ejemplo.es, mal@ejemplo.es, Marta@ejemplo.es" },
    });
    expect(screen.getByText("marta@ejemplo.es ya está en el equipo: se queda como está.")).toBeInTheDocument();
    await elegir(/Enviar 3 invitaciones/);

    expect(
      await screen.findByText(
        "Invitación enviada a ana@ejemplo.es. luis@ejemplo.es ya tenía cuenta: está en el equipo.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Correos")).toHaveValue("mal@ejemplo.es");
    expect(screen.getByRole("alert")).toHaveTextContent("Ya tiene una invitación");
    expect(escrituras(fetchMock)).toEqual(
      ["ana", "luis", "mal"].map((quien) => [
        "POST",
        `${API}/members`,
        { email: `${quien}@ejemplo.es`, role: "member" },
      ]),
    );
  });

  it("si un correo no sale lo dice, y no lo cuenta como enviado", async () => {
    fetchMock = servir((url, metodo, init) => {
      if (metodo !== "POST") return api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, {});
      return { id: 9, email_sent: !String(init?.body).includes("luis") };
    });
    pintar();
    await elegir(/^Invitar/);
    expect(screen.getByText(/Si invitas a varias el mismo día, alguna puede tener que esperar/)).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Correos"), {
      target: { value: "ana@ejemplo.es, luis@ejemplo.es" },
    });
    await elegir(/Enviar 2 invitaciones/);

    // A una dirección que rebotó no se le vuelve a escribir: esperar no lo arregla.
    const dicho = await screen.findByText(
      /^Invitación enviada a ana@ejemplo\.es\. .*no salió para luis@ejemplo\.es.*dirección.*«Reenviar».*otro correo/,
    );
    // Con el tono de aviso, no con el de un envío que salió bien.
    expect(dicho.closest("p")).toHaveClass("bg-warning/5");
  });

  it.each([
    [true, /^Enviada otra vez a nuria@ejemplo\.es/],
    [false, /^El correo a nuria@ejemplo\.es no salió, y el enlace que tenía ya no vale.*más tarde.*otro correo/],
  ])(
    "al reenviar con email_sent=%s lo dice, y se sigue mirando la invitación que la sustituye",
    async (email_sent, dicho) => {
      fetchMock = servir((url, metodo) => {
        if (metodo !== "POST") return api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, {});
        // Como la API: la vieja se anula y la nueva tiene otro id.
        const nueva = { ...NURIA, id: 6, status: "invited", expires_at: "2099-01-01T10:00:00Z" };
        api[`GET ${API}/invitations`] = [nueva];
        return { ...nueva, email_sent };
      });
      pintar();
      await elegir(/nuria@ejemplo\.es/);
      await elegir(/^Reenviar/);
      const aviso = await screen.findByText(dicho);
      expect(aviso.closest("p")!.classList.contains("bg-warning/5")).toBe(!email_sent);
      expect(ficha().getByText("nuria@ejemplo.es")).toBeInTheDocument();
      expect(ficha().getByRole("button", { name: "Reenviar" })).toBeEnabled();
    },
  );

  it("si el correo reenviado contesta tarde, no quita el «Deshacer» de lo que se hizo entre medias", async () => {
    let contestar = (_: Response) => {};
    api[`PUT ${API}/members/3`] = {};
    fetchMock = servir((url, metodo) =>
      url.endsWith("/resend")
        ? new Promise<Response>((listo) => {
            contestar = listo;
          })
        : (api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, {})),
    );
    pintar();
    await elegir(/nuria@ejemplo\.es/);
    await elegir(/^Reenviar/);
    await elegir(/^Pablo/);
    fireEvent.click(ficha().getByRole("button", { name: "Quitar del equipo" }));
    await elegir(/Quitar a Pablo y pasar su oferta/);
    expect(await screen.findByText(/^Pablo ya no está/)).toBeInTheDocument();

    await act(async () => contestar(respuesta(200, { ...NURIA, id: 6, email_sent: true })));
    expect(await screen.findByText(/^Enviada otra vez a nuria@ejemplo\.es.* Pablo ya no está/)).toBeInTheDocument();
    expect(await boton(/Deshacer/)).toBeEnabled();
  });

  it("al retirar una invitación lo dice aunque su ficha ya no esté", async () => {
    fetchMock = servir((url, metodo) => {
      if (metodo === "DELETE") {
        api[`GET ${API}/invitations`] = [];
        return { status: "revoked" };
      }
      return api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, {});
    });
    pintar();
    await elegir(/nuria@ejemplo\.es/);
    await elegir(/^Retirar/);
    expect(await screen.findByText("El enlace de nuria@ejemplo.es ya no vale.")).toBeInTheDocument();
    expect(ficha().getByText("Irene (tú)")).toBeInTheDocument();
  });

  it("si se cierra el formulario mientras se envía, dice también a quién no se pudo invitar", async () => {
    let contestar = (_: Response) => {};
    fetchMock = servir((url, metodo) =>
      metodo === "POST"
        ? new Promise<Response>((listo) => {
            contestar = listo;
          })
        : (api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, {})),
    );
    pintar();
    await elegir(/^Invitar/);
    fireEvent.change(await screen.findByLabelText("Correos"), {
      target: { value: "luis@ejemplo.es" },
    });
    await elegir(/^Enviar invitación/);
    // Al acabar, el campo se reescribe con lo que falló: entre medias no se toca.
    await waitFor(() => expect(screen.getByLabelText("Correos")).toHaveAttribute("readonly"));

    await elegir(/^Pablo/);
    await act(async () => contestar(respuesta(409, { detail: "Ya tiene una invitación" })));
    expect(
      await screen.findByText("No se pudo invitar a luis@ejemplo.es: Ya tiene una invitación"),
    ).toBeInTheDocument();
    expect(ficha().getByText("Pablo")).toBeInTheDocument();
    expect(screen.queryByLabelText("Correos")).not.toBeInTheDocument();
  });

  it("quien administra no puede reenviar la de otro administrador, que solo invita la propiedad", async () => {
    api[`GET ${API}/invitations`] = [{ ...NURIA, role: "admin" }];
    pintar({ role: "admin" });
    await elegir(/nuria@ejemplo\.es/);
    expect(await boton("Retirar")).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Reenviar" })).not.toBeInTheDocument();
  });

  it.each([
    ["Reenviar", "POST", `${API}/invitations/5/resend`],
    ["Retirar", "DELETE", `${API}/invitations/5`],
  ])("«%s» actúa sobre la invitación elegida", async (accion, metodo, ruta) => {
    api[`${metodo} ${ruta}`] = {};
    pintar();
    await elegir(/nuria@ejemplo\.es/);
    await elegir(new RegExp(`^${accion}`));
    await waitFor(() => expect(escrituras(fetchMock).map(([m, r]) => [m, r])).toEqual([[metodo, ruta]]));
  });
});
