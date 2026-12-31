/**
 * Equipo › Actividad: qué ofertas se han quedado quietas y qué se hace con ellas ahí
 * mismo: preguntar a quien la lleva, dejarla en otras manos y arrepentirse.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Organization } from "@/hooks/use-organization";
import { conProveedores } from "@/test/proveedores";
import { escrituras, respuesta, servir } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
const { sesion } = vi.hoisted(() => ({ sesion: { user: { user_id: 1 } } }));
vi.mock("@/lib/auth", () => ({ useSession: () => sesion }));
// Los dos tienen sus propios tests; aquí importa cuándo se montan.
vi.mock("../cambios", () => ({ Cambios: () => <p>lo que ha cambiado</p> }));
vi.mock("../../../../direccion/_components/actividad-equipo", () => ({
  ActividadEquipo: ({ usuario }: { usuario: number | null }) => (
    <p>movimiento a movimiento{usuario == null ? "" : ` de ${usuario}`}</p>
  ),
}));

import { irA } from "@/test/navegacion-superficial";
import { ActividadView } from "../actividad-view";

const ACME: Organization = { id: 7, name: "Acme", role: "owner", is_personal: false, created_at: "2026-01-01" };
const miembro = (user_id: number, role: string, display_name: string, status = "active") => ({
  organization_id: 7,
  user_id,
  role,
  status,
  created_at: `2026-01-0${user_id}`,
  updated_at: "2026-01-01",
  display_name,
  email: null,
});
const EQUIPO = [
  miembro(1, "owner", "Irene Soto"),
  miembro(2, "member", "Ana Vega"),
  miembro(3, "member", "Pablo Gil"),
  miembro(4, "viewer", "Lucía Mas"),
];
const paso = (dia: number, actor: string, actor_user_id: number, extra = {}) => ({
  dia,
  cuando: "2027-01-01T10:00:00Z",
  evento: "comentario",
  cambios: [],
  detalle: null,
  actor,
  actor_user_id,
  fuerza: 1,
  movimientos: 1,
  ...extra,
});
const METRO = {
  pursuit_id: 11,
  licitacion_id: "ES-11",
  titulo: "Gobierno del dato",
  organo: "Metro de Madrid",
  status: "qualifying",
  plazo: null,
  responsable_user_id: 2 as number | null,
  responsable: "Ana Vega" as string | null,
  momentos: [paso(0, "Ana Vega", 2, { evento: "pursuit.created", fuerza: 3 }), paso(1, "Ana Vega", 2)],
  dias_sin_moverse: 12,
  quieta: true,
  tareas: [{ user_id: 2, tarea_ids: [31, 32] }],
};
const AENA = {
  ...METRO,
  pursuit_id: 12,
  licitacion_id: "ES-12",
  titulo: "Soporte de SAP",
  organo: "Aena",
  responsable_user_id: 3,
  responsable: "Pablo Gil",
  momentos: [paso(13, "Pablo Gil", 3)],
  dias_sin_moverse: 0,
  quieta: false,
  tareas: [],
};

let ofertas: Record<string, unknown>[];
let falla: string | null;

beforeEach(() => {
  sesion.user = { user_id: 1 };
  ofertas = [AENA, METRO];
  falla = null;
});
afterEach(() => irA("/equipo?tab=actividad"));

/** `antes` contesta a lo que quiera; lo que deje sin contestar sigue su camino. */
function pintar(organizacion = ACME, canManage = true, antes: (url: string) => unknown = () => undefined) {
  const fetchMock = servir((url, metodo) => {
    const contestado = antes(url);
    if (contestado) return contestado;
    if (falla && url.includes(falla)) return respuesta(500, { detail: "boom" });
    if (url.startsWith("/api/v1/organizations/7/members")) return EQUIPO;
    if (url.startsWith("/api/v1/pursuits/pulso"))
      return {
        organization_id: 7,
        desde: "2026-12-20",
        hasta: "2027-01-02",
        ofertas,
        movidas_semana: 1,
        quietas: 1,
        personas: [
          { user_id: 1, ofertas: 2 },
          { user_id: 2, ofertas: 1 },
        ],
        truncado: false,
      };
    if (url.includes("/comments") && metodo === "POST") return respuesta(201, { id: 90, pursuit_id: 11 });
    if (metodo === "DELETE") return new Response(null, { status: 204 });
    return { id: 11 };
  });
  render(<ActividadView organizacion={organizacion} canManage={canManage} onVer={vi.fn()} />, {
    wrapper: conProveedores(),
  });
  return fetchMock;
}

const ficha = () => screen.findByRole("region", { name: "Oferta elegida" });
const pulsar = async (nombre: string | RegExp) => fireEvent.click(await screen.findByRole("button", { name: nombre }));
/** Las escrituras hechas, como «MÉTODO ruta» y su cuerpo. */
const hechas = (fetchMock: ReturnType<typeof pintar>) =>
  escrituras(fetchMock).map(([metodo, url, cuerpo]) => ({
    que: `${metodo} ${url.replace("/api/v1/pursuits/", "").split("?")[0]}`,
    cuerpo,
  }));
const rutas = (fetchMock: ReturnType<typeof pintar>) => hechas(fetchMock).map(({ que }) => que);

describe("ActividadView", () => {
  it("abre por la que lleva días quieta y deja mirar cualquier otra, día a día", async () => {
    pintar();
    expect(await screen.findByRole("heading", { name: /Metro de Madrid lleva 12 días quieta\./ })).toBeInTheDocument();
    const abierta = within(await ficha());
    expect(abierta.getByRole("heading", { name: "Metro de Madrid" })).toBeInTheDocument();
    expect(abierta.getByText("Escribió en la conversación")).toBeInTheDocument();
    expect(abierta.getByRole("link", { name: "Abrir la oferta" })).toHaveAttribute("href", "/oportunidades/11");

    fireEvent.click(abierta.getByRole("button", { name: "Movimiento anterior" }));
    expect(abierta.getByText("Abrió la oferta")).toBeInTheDocument();
    expect(abierta.getByRole("button", { name: "Movimiento anterior" })).toBeDisabled();

    // La que se mueve no pide nada.
    await pulsar(/^Aena.*La lleva Pablo Gil/);
    expect(abierta.getByRole("heading", { name: "Aena" })).toBeInTheDocument();
    expect(abierta.queryByText(/Sigue viva/)).toBeNull();
  });

  it("preguntar escribe en la oferta nombrando a quien la lleva, y deshacer borra el mensaje", async () => {
    const fetchMock = pintar();
    await pulsar("Preguntar a Ana");
    expect(screen.getByLabelText("Pregunta a Ana")).toHaveFocus();
    fireEvent.change(screen.getByLabelText("Pregunta a Ana"), { target: { value: "¿Seguimos?" } });
    await pulsar("Enviar");

    // El cuadro donde estaba el foco se ha ido.
    const dicho = await screen.findByText("Preguntado. Le llega un aviso a Ana.");
    expect(dicho.closest("p")).toHaveFocus();
    expect(hechas(fetchMock)[0]).toMatchObject({ cuerpo: { body: "@{Ana Vega} ¿Seguimos?" } });

    await pulsar("Deshacer");
    await waitFor(() => expect(rutas(fetchMock)).toEqual(["POST 11/comments", "DELETE 11/comments/90"]));
    expect(await screen.findByRole("button", { name: "Preguntar a Ana" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Metro de Madrid" })).toHaveFocus();
  });

  it("mientras se pasa sigue abierta la misma, aunque ya no sea la primera de las quietas", async () => {
    const OTRA = { ...METRO, pursuit_id: 13, licitacion_id: "ES-13", organo: "Correos", dias_sin_moverse: 8 };
    ofertas = [METRO, OTRA];
    let soltar = (_: unknown) => {};
    const ultima = new Promise((resuelve) => (soltar = resuelve));
    pintar(undefined, undefined, (url) => (url.includes("/tasks/32") ? ultima : undefined));
    const abierta = within(await ficha());
    // En cuanto cambia de manos, la API ya no la da por quieta.
    ofertas = [{ ...METRO, dias_sin_moverse: 0, quieta: false }, OTRA];
    await pulsar(/^Pasarla a Pablo/);
    expect(await screen.findByRole("heading", { name: /Correos lleva 8 días quieta\./ })).toBeInTheDocument();
    expect(abierta.getByRole("heading", { name: "Metro de Madrid" })).toBeInTheDocument();
    soltar({ id: 32 });
    expect(await screen.findByText("Ahora la lleva Pablo.")).toBeInTheDocument();
  });

  it("con el filtro puesto, la que se pasa a otra persona sigue abierta y se puede deshacer", async () => {
    irA("/equipo?tab=actividad&persona=2");
    const OTRA = { ...METRO, pursuit_id: 13, licitacion_id: "ES-13", organo: "Correos" };
    ofertas = [{ ...METRO, momentos: [] }, OTRA];
    pintar();
    const abierta = within(await ficha());
    expect(abierta.getByRole("heading", { name: "Metro de Madrid" })).toBeInTheDocument();
    // Ya no es de Ana ni pasó por ella: sale de su lista.
    ofertas = [{ ...METRO, momentos: [], responsable_user_id: 3, responsable: "Pablo Gil", quieta: false }, OTRA];
    await pulsar(/^Pasarla a Pablo/);
    expect(await screen.findByText("Ahora la lleva Pablo.")).toBeInTheDocument();
    await waitFor(() =>
      expect(within(screen.getByRole("list", { name: "Ofertas abiertas" })).getAllByRole("listitem")).toHaveLength(1),
    );
    expect(abierta.getByRole("heading", { name: "Metro de Madrid" })).toBeInTheDocument();
    expect(abierta.getByRole("button", { name: "Deshacer" })).toBeEnabled();
  });

  it("pasarla cambia quién la lleva y sus tareas; deshacer lo devuelve todo", async () => {
    const fetchMock = pintar();
    // Pablo no lleva ninguna: Lucía solo mira, y no se propone.
    await pulsar("Pasarla a Pablo, que no lleva ninguna");

    expect(await screen.findByText("Ahora la lleva Pablo.")).toBeInTheDocument();
    expect(rutas(fetchMock)).toEqual(["PATCH 11", "PATCH 11/tasks/31", "PATCH 11/tasks/32"]);
    expect(hechas(fetchMock)[0]).toMatchObject({ cuerpo: { responsible_user_id: 3 } });
    expect(hechas(fetchMock)[1]).toMatchObject({ cuerpo: { responsable_user_id: 3 } });

    await pulsar("Deshacer");
    await waitFor(() => expect(hechas(fetchMock)).toHaveLength(6));
    expect(hechas(fetchMock)[3]).toMatchObject({ cuerpo: { responsible_user_id: 2 } });
    expect(hechas(fetchMock)[5]).toMatchObject({ cuerpo: { responsable_user_id: 2 } });
  });

  it("si una tarea no cambia de manos, lo dice", async () => {
    falla = "/tasks/32";
    pintar();
    await pulsar(/^Pasarla a Pablo/);
    expect(await screen.findByText("Ahora la lleva Pablo. Una tarea sigue donde estaba.")).toBeInTheDocument();
  });

  it("si no se puede pasar, la oferta se queda como estaba y se puede volver a intentar", async () => {
    falla = "/pursuits/11";
    const fetchMock = pintar();
    await pulsar(/^Pasarla a Pablo/);
    await waitFor(() => expect(rutas(fetchMock)).toEqual(["PATCH 11"]));
    await waitFor(() => expect(screen.getByRole("button", { name: /^Pasarla a Pablo/ })).toBeEnabled());
    expect(screen.queryByText(/Ahora la lleva/)).toBeNull();
  });

  it("si la llevaba alguien que ya no está, no se ofrece devolvérsela", async () => {
    ofertas = [{ ...METRO, responsable_user_id: 9, responsable: "Diego Paz", tareas: [] }];
    pintar();
    expect(await screen.findByText("La llevaba Diego Paz, que ya no está.")).toBeInTheDocument();
    await pulsar(/^Pasarla a Pablo/);
    expect(await screen.findByText("Ahora la lleva Pablo.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deshacer" })).toBeNull();
  });

  it("a otra persona se la elige por su nombre", async () => {
    const fetchMock = pintar();
    await pulsar("Elegir a otra persona");
    // Las fichas del filtro también llevan su nombre.
    fireEvent.click(within(await ficha()).getByRole("button", { name: /Irene/ }));
    expect(await screen.findByText("Ahora la llevas tú.")).toBeInTheDocument();
    expect(hechas(fetchMock)[0]).toMatchObject({ cuerpo: { responsible_user_id: 1 } });
  });

  it("quien la lleva cuenta cómo va, sin nombrarse", async () => {
    sesion.user = { user_id: 2 };
    const fetchMock = pintar({ ...ACME, role: "member" }, false);
    await pulsar("Contar cómo va");
    fireEvent.change(screen.getByLabelText("Cuenta cómo va"), { target: { value: "Esperando al socio" } });
    await pulsar("Enviar");
    expect(await screen.findByText("Ya lo sabe tu equipo.")).toBeInTheDocument();
    expect(hechas(fetchMock)[0]).toMatchObject({ cuerpo: { body: "Esperando al socio" } });
  });

  it("si quien la llevaba ya no está, no se le pregunta: se pasa, y sin vuelta a quien se fue", async () => {
    ofertas = [{ ...METRO, responsable_user_id: null, responsable: null, tareas: [] }];
    pintar();
    expect(await screen.findByText("No la lleva nadie.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Preguntar/ })).toBeNull();
    await pulsar(/^Pasarla a Pablo/);
    expect(await screen.findByText("Ahora la lleva Pablo.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deshacer" })).toBeNull();
  });

  it("quien solo mira ve que está quieta, sin botones que la API le negaría", async () => {
    pintar({ ...ACME, role: "viewer" }, false);
    expect(await screen.findByText(/¿Sigue viva\?/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Preguntar|Pasarla|Contar/ })).toBeNull();
  });

  it("filtrar por una persona queda en la URL y se quita volviendo a pulsarla", async () => {
    pintar();
    await pulsar("Pablo");
    expect(window.location.search).toBe("?tab=actividad&persona=3");
    expect(await screen.findByRole("heading", { name: /En qué anda Pablo\./ })).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Ofertas abiertas" })).getAllByRole("listitem")).toHaveLength(1);
    await pulsar("Pablo");
    expect(window.location.search).toBe("?tab=actividad");
  });

  it("con una persona que ya no está, el enlace enseña a todo el equipo", async () => {
    irA("/equipo?tab=actividad&persona=99");
    pintar();
    expect(await screen.findByRole("heading", { name: /1 oferta se ha movido esta semana\./ })).toBeInTheDocument();
    // También abajo: un título de todos con la lista de quien se fue diría que nadie ha hecho nada.
    await pulsar("Ver todos");
    expect(await screen.findByText("movimiento a movimiento")).toBeInTheDocument();
  });

  it("lo que ha cambiado en el equipo, solo para quien administra; el listado entero, cuando se pide", async () => {
    pintar();
    expect(await screen.findByText("lo que ha cambiado")).toBeInTheDocument();
    expect(screen.queryByText("movimiento a movimiento")).toBeNull();
    await pulsar("Ver todos");
    expect(await screen.findByText("movimiento a movimiento")).toBeInTheDocument();
  });

  it("un miembro ve el listado de entrada y nada de la configuración", async () => {
    pintar({ ...ACME, role: "member" }, false);
    expect(await screen.findByText("movimiento a movimiento")).toBeInTheDocument();
    expect(screen.queryByText("lo que ha cambiado")).toBeNull();
  });

  it("sin ofertas abiertas lo dice, y un fallo se puede reintentar", async () => {
    ofertas = [];
    pintar();
    expect(await screen.findByRole("heading", { name: /Todavía no hay ofertas abiertas\./ })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Oferta elegida" })).toBeNull();
  });

  it("si el pulso no se lee, se dice y se puede reintentar", async () => {
    falla = "/pulso";
    pintar();
    expect(await screen.findByText("No se pudo cargar en qué anda el equipo")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});
