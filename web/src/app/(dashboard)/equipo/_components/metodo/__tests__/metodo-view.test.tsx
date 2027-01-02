/**
 * Equipo › Método: se ensaya en pantalla, se guarda para todos y no se pierde nada por
 * el camino (CU-06: los pesos y el corte de la matriz go/no-go).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Organization } from "@/hooks/use-organization";
import { pursuitKeys } from "@/lib/query-keys";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";

const { toastSuccess } = vi.hoisted(() => ({ toastSuccess: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: vi.fn() } }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { irA } from "@/test/navegacion-superficial";
import { MetodoView } from "../metodo-view";

const API = "/api/v1/organizations";
const ACME: Organization = { id: 7, name: "Acme", role: "owner", is_personal: false, created_at: "2026-01-01" };
const CRITERIOS = ["encaje", "capacidad", "competencia", "rentabilidad", "riesgo"];
const PESOS = {
  organization_id: 7,
  umbral: 3,
  criterios: CRITERIOS.map((criterio) => ({ criterio, etiqueta: criterio, invertido: false, peso: 1 })),
};
const oferta = (pursuit_id: number, organo: string, total: number | null, pasa: boolean) => ({
  pursuit_id,
  titulo: `Expediente ${pursuit_id}`,
  organo,
  total,
  pasa,
  criterios_puntuados: 5,
});
const DE_SERIE = { identified: 10, qualifying: 20, go_no_go: 30, preparing: 50, submitted: 60 };
const AJUSTES = {
  ...respuestaDeContrato("/api/v1/organizations/{organization_id}/settings"),
  probabilidades_etapa: { preparing: 70 },
  probabilidades_etapa_default: DE_SERIE,
};
const PROGRAMACION = {
  organization_id: 7,
  tipo: "pipeline_semanal",
  activo: false,
  dia_semana: 0,
  hora_utc: 7,
  destinatarios: null,
  ultimo_envio_at: null,
  ultimo_estado: null,
};
const miembro = (user_id: number, role: string, display_name: string, email: string) => ({
  organization_id: 7,
  user_id,
  role,
  status: "active",
  created_at: "2026-01-01",
  updated_at: "2026-01-01",
  display_name,
  email,
});

/** Lo guardado en el servidor, que otra persona puede cambiar con la pantalla abierta. */
let servidor: Record<string, unknown>;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2027-01-04T09:00:00Z") });
  toastSuccess.mockReset();
  servidor = {
    [`${API}/go-no-go/weights`]: PESOS,
    [`${API}/go-no-go/efecto`]: {
      umbral: 3,
      ofertas: [oferta(1, "Osakidetza", 4, true), oferta(2, "Metro de Madrid", 2.5, false)],
      puntuadas: 2,
      pasan: 1,
      truncado: false,
    },
    [`${API}/7/plantilla-tareas`]: {
      organization_id: 7,
      etapa: "preparing",
      tareas: [{ titulo: "Leer el pliego", dias_antes_limite: 10 }],
      puede_editar: true,
      max_tareas: 20,
    },
    [`${API}/7/settings`]: AJUSTES,
    [`${API}/7/report-schedule`]: PROGRAMACION,
    [`${API}/7/report-schedule/vista-previa`]: respuestaDeContrato(
      "/api/v1/organizations/{organization_id}/report-schedule/vista-previa",
    ),
    [`${API}/7/members`]: [
      miembro(1, "owner", "Irene Soto", "irene@acme.es"),
      miembro(2, "admin", "Marta Ruiz", "marta@acme.es"),
      miembro(3, "member", "Pablo Gil", "pablo@acme.es"),
    ],
    "/api/v1/pursuits/pulso": {
      organization_id: 7,
      personas: [],
      // El 27 de enero de 2027 es miércoles: diez días antes, domingo.
      ofertas: [{ organo: "Osakidetza", titulo: "Expediente 1", plazo: "2027-01-27", status: "go_no_go" }],
    },
    "/api/v1/pursuits/metrics": {
      ...respuestaDeContrato("/api/v1/pursuits/metrics"),
      pipeline_por_etapa: { preparing: 100_000 },
    },
  };
});
afterEach(() => {
  vi.useRealTimers();
  irA("/equipo?tab=metodo");
});

/** `antes` contesta a lo que quiera; lo que deje sin contestar lo contesta `servidor`. */
function pintar({
  parada = "",
  organizacion = ACME,
  canManage = true,
  client = crearQueryClientDePrueba(),
  antes = (_url: string, _metodo: string): unknown => undefined,
} = {}) {
  irA(`/equipo?tab=metodo${parada && `#${parada}`}`);
  const api = servir((url, metodo, init) => {
    const contestado = antes(url, metodo);
    if (contestado) return contestado;
    const ruta = url.split("?")[0] ?? "";
    if (!(ruta in servidor)) return respuesta(404, { detail: ruta });
    const guardado = servidor[ruta];
    if (guardado instanceof Response || metodo !== "PUT") return guardado;
    return { ...(guardado as object), ...JSON.parse(String(init?.body)) };
  });
  render(<MetodoView organizacion={organizacion} canManage={canManage} />, { wrapper: conProveedores(client) });
  return api;
}

const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const pulsar = (name: string | RegExp) => fireEvent.click(boton(name));
const guardar = () => pulsar("Guardar para el equipo");
const titular = () => screen.getByRole("heading", { level: 2 });
/** Lo último que se guardó. El ensayo de los pesos también escribe (`POST`), y puede llegar después. */
const guardado = (api: Parameters<typeof escrituras>[0]) =>
  escrituras(api)
    .filter(([metodo]) => metodo === "PUT")
    .at(-1);

describe("¿Vas a por ella?", () => {
  it("cambiar un peso lo ensaya con las ofertas de verdad, y guardar manda pesos y corte", async () => {
    const client = crearQueryClientDePrueba();
    const matriz = [...pursuitKeys.goNoGo(9), 7];
    client.setQueryData(matriz, {});
    const api = pintar({ client });

    expect(await screen.findByRole("link", { name: "Osakidetza" })).toHaveAttribute("href", "/oportunidades/1");
    expect(titular()).toHaveTextContent("Así vive una oferta en tu equipo. 1 de 2 pasaría hoy el corte.");
    expect(screen.queryByRole("button", { name: /Guardar/ })).not.toBeInTheDocument();

    pulsar("Encaje: más");
    pulsar("Corte: más");
    expect(boton(/¿Vas a por ella\?/)).toHaveTextContent("Desde 3,5 de 5");
    const decision = { pesos: { encaje: 2, capacidad: 1, competencia: 1, rentabilidad: 1, riesgo: 1 }, umbral: 3.5 };
    await waitFor(() =>
      expect(escrituras(api)).toContainEqual(["POST", `${API}/go-no-go/efecto?organization_id=7`, decision]),
    );
    expect(escrituras(api).some(([metodo]) => metodo === "PUT")).toBe(false);

    guardar();
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Guardado para todo el equipo."));
    expect(escrituras(api)).toContainEqual(["PUT", `${API}/go-no-go/weights?organization_id=7`, decision]);
    // El total de cada ficha lo calcula el servidor con estos pesos.
    expect(client.getQueryState(matriz)?.isInvalidated).toBe(true);
    await waitFor(() => expect(screen.queryByRole("button", { name: /Guardar/ })).not.toBeInTheDocument());
  });

  it("si no caben todas las ofertas en el ensayo, no dice que sean todas", async () => {
    pintar({
      antes: (url) =>
        url.includes("/go-no-go/efecto")
          ? { ...(servidor[`${API}/go-no-go/efecto`] as object), truncado: true }
          : undefined,
    });
    expect(
      await screen.findByRole("heading", { name: /^Tus \d+ ofertas más recientes por decidir$/ }),
    ).toBeInTheDocument();
  });

  it("el último criterio que pesa no baja de ahí: con todos a cero no habría con qué decidir", async () => {
    servidor[`${API}/go-no-go/weights`] = {
      ...PESOS,
      criterios: PESOS.criterios.map((fila, i) => ({ ...fila, peso: i ? 0 : 2 })),
    };
    pintar();
    await screen.findByRole("button", { name: "Encaje: menos" });
    pulsar("Encaje: menos");
    expect(boton("Encaje: menos")).toBeDisabled();
    expect(boton("Riesgo: menos")).toBeDisabled();
    expect(boton("Riesgo: más")).toBeEnabled();
  });

  it("descartar vuelve a lo guardado", async () => {
    pintar();
    await screen.findByRole("button", { name: "Encaje: más" });
    pulsar("Encaje: más");
    pulsar("Descartar");
    expect(screen.queryByRole("button", { name: /Guardar/ })).not.toBeInTheDocument();
  });

  it("lo que se toca mientras se guarda no se pierde: sigue sin guardar", async () => {
    let contestar = (_: unknown) => {};
    const enEspera = new Promise((resuelve) => (contestar = resuelve));
    pintar({ antes: (url, metodo) => (metodo === "PUT" && url.includes("/weights") ? enEspera : undefined) });
    await screen.findByRole("button", { name: "Encaje: más" });
    pulsar("Encaje: más");
    guardar();
    pulsar("Corte: más");
    contestar({ ...PESOS, criterios: PESOS.criterios.map((fila, i) => ({ ...fila, peso: i ? 1 : 2 })) });

    await waitFor(() => expect(boton("Guardar para el equipo")).toBeEnabled());
    expect(boton(/¿Vas a por ella\?/)).toHaveTextContent("Desde 3,5 de 5");
  });

  it("si la API falla, lo dice y ofrece reintentar en vez de enseñar unos pesos de partida", async () => {
    servidor[`${API}/go-no-go/weights`] = respuesta(500, { detail: "roto" });
    pintar();
    const aviso = await screen.findByRole("alert");
    expect(within(aviso).getByText("No se pudo leer cómo trabaja tu equipo")).toBeInTheDocument();
    expect(within(aviso).getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});

describe("¿Qué hay que hacer?", () => {
  it("avisa de la que cae en fin de semana, y moverla un día lo arregla", async () => {
    const api = pintar({ parada: "tareas" });
    expect(await screen.findByText("domingo 17 ene")).toBeInTheDocument();
    expect(titular()).toHaveTextContent("Leer el pliego cae en domingo.");

    pulsar("Leer el pliego, días antes: menos");
    expect(screen.getByText("lunes 18 ene")).toBeInTheDocument();
    expect(titular()).toHaveTextContent("Ninguna tarea cae en fin de semana.");

    pulsar("Pedir la garantía provisional");
    guardar();
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    // La nueva entra en su sitio de la cuenta atrás.
    const tareas = [
      { titulo: "Pedir la garantía provisional", dias_antes_limite: 14 },
      { titulo: "Leer el pliego", dias_antes_limite: 9 },
    ];
    expect(escrituras(api).filter(([metodo]) => metodo === "PUT")).toEqual([
      ["PUT", `${API}/7/plantilla-tareas`, { tareas }],
    ]);
  });

  it("una sin nombre no se guarda, y vaciar los días la deja sin fecha", async () => {
    const api = pintar({ parada: "tareas" });
    const dias = await screen.findByLabelText("Leer el pliego, días antes de entregar");
    fireEvent.change(dias, { target: { value: "" } });
    expect(screen.getByText("Sin fecha")).toBeInTheDocument();

    pulsar("Otra");
    expect(screen.getByText("Falta el nombre de una tarea.")).toBeInTheDocument();
    expect(boton("Guardar para el equipo")).toBeDisabled();
    pulsar("Quitar: Tarea sin nombre");
    guardar();
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    expect(guardado(api)?.[2]).toEqual({ tareas: [{ titulo: "Leer el pliego", dias_antes_limite: null }] });
  });
});

describe("¿Cuánto cuenta?", () => {
  it("la cuenta cambia al mover una fase, y se guardan solo las tocadas", async () => {
    const api = pintar({ parada: "probabilidades" });
    const preparando = await screen.findByLabelText("Preparando oferta, por ciento");
    expect(preparando).toHaveValue("70");
    await waitFor(() => expect(titular()).toHaveTextContent(/De 100.mil € en juego, cuenta con 70.mil €/));

    // Un tope que la API rechazaría no llega a escribirse.
    fireEvent.change(screen.getByLabelText("Presentada, por ciento"), { target: { value: "150" } });
    expect(screen.getByLabelText("Presentada, por ciento")).toHaveValue("100");
    fireEvent.change(preparando, { target: { value: "50" } });
    expect(titular()).toHaveTextContent(/cuenta con 50.mil €/);

    // Otra persona guarda con esta pantalla ya abierta.
    servidor[`${API}/7/settings`] = { ...AJUSTES, probabilidades_etapa: { preparing: 70, identified: 5 } };
    guardar();
    const guardado = { probabilidades_etapa: { identified: 5, submitted: 100 } };
    await waitFor(() => expect(escrituras(api)).toContainEqual(["PUT", `${API}/7/settings`, guardado]));
  });

  it("si no se lee cuánto hay en cada fase lo dice, y no que no haya nada", async () => {
    servidor["/api/v1/pursuits/metrics"] = respuesta(500, { detail: "roto" });
    pintar({ parada: "probabilidades" });
    expect(await screen.findByText("No se pudo leer cuánto hay en cada fase")).toBeInTheDocument();
    expect(screen.queryByText("Ahora, sin importes")).not.toBeInTheDocument();
  });
});

describe("¿Quién se entera?", () => {
  it("encender sin elegir a nadie manda `null`: quienes administren el día de cada envío", async () => {
    const api = pintar({ parada: "informe" });
    expect(titular()).toHaveTextContent("Así vive una oferta en tu equipo.");
    fireEvent.click(await screen.findByRole("switch", { name: "Enviar el resumen" }));
    await waitFor(() => expect(titular()).toHaveTextContent("2 personas reciben el resumen."));
    // Lo que contaría, con las cifras de la API.
    expect(await screen.findByText("cierran en 14 días")).toBeInTheDocument();
    expect(screen.getByText("presentadas sin resultado")).toBeInTheDocument();
    expect(screen.getByText(/^En 2027 llevas 210\.000\s€ de 900\.000\s€ y acabarías en 640\.000\s€\.$/)).toBeVisible();
    guardar();
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    expect(guardado(api)).toEqual([
      "PUT",
      `${API}/7/report-schedule`,
      { activo: true, dia_semana: 0, hora_utc: 7, destinatarios: null },
    ]);
  });

  it("se marca a quien sea y se añade un correo de fuera; con nadie marcado no se guarda", async () => {
    servidor[`${API}/7/report-schedule`] = { ...PROGRAMACION, activo: true };
    const api = pintar({ parada: "informe" });
    fireEvent.click(await screen.findByRole("button", { name: "Irene Soto", pressed: true }));
    pulsar("Marta Ruiz");
    // La API leería una lista vacía como «quienes administran»: lo contrario de lo que se ve.
    expect(screen.getByText("Marca a alguien, o apaga el resumen.")).toBeInTheDocument();
    expect(boton("Guardar para el equipo")).toBeDisabled();

    pulsar("Pablo Gil");
    pulsar("Añadir un correo de fuera");
    const campo = screen.getByLabelText(/Correo de fuera/);
    fireEvent.change(campo, { target: { value: "no-es@correo" } });
    pulsar("Añadir");
    expect(screen.getByText("Revisa no-es@correo.")).toBeInTheDocument();
    fireEvent.change(campo, { target: { value: "comite@fuera.es" } });
    pulsar("Añadir");
    expect(boton("Quitar comite@fuera.es")).toBeInTheDocument();

    guardar();
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    expect(guardado(api)?.[2]).toMatchObject({ destinatarios: ["pablo@acme.es", "comite@fuera.es"] });
  });

  it("sin saber quién está en el equipo no deja tocar la lista ni dice que no lo recibe nadie", async () => {
    servidor[`${API}/7/report-schedule`] = { ...PROGRAMACION, activo: true };
    servidor[`${API}/7/members`] = respuesta(500, { detail: "roto" });
    servidor[`${API}/7/report-schedule/vista-previa`] = respuesta(500, { detail: "roto" });
    pintar({ parada: "informe" });
    expect(await screen.findByText("No se pudo leer quién está en el equipo")).toBeInTheDocument();
    // Añadir un correo aquí dejaría sin resumen a quienes administran.
    expect(screen.queryByRole("button", { name: "Añadir un correo de fuera" })).not.toBeInTheDocument();
    expect(titular()).toHaveTextContent("Lo reciben quienes administran.");
    expect(await screen.findByText("No se pudo leer lo que contaría")).toBeInTheDocument();
  });

  it("explica el último envío en vez de enseñar su código", async () => {
    servidor[`${API}/7/report-schedule`] = {
      ...PROGRAMACION,
      ultimo_envio_at: "2026-12-28T07:12:00Z",
      ultimo_estado: "enviado:2/3",
    };
    pintar({ parada: "informe" });
    expect(await screen.findByText(/enviado a 2 de 3; los demás correos se rechazaron/)).toBeInTheDocument();
  });
});

describe("quién ve qué", () => {
  it("quien no administra lo lee todo menos el resumen, que ni se pide, y no toca nada", async () => {
    const api = pintar({ canManage: false });
    expect(await screen.findByRole("link", { name: "Osakidetza" })).toBeInTheDocument();
    expect(screen.getByText("Lo cambia quien administra el equipo.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /: (más|menos)$/ })).not.toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Paradas" })).getAllByRole("button")).toHaveLength(3);
    expect(pedidas(api, "report-schedule")).toEqual([]);
    // Un enlace a la parada que no se tiene cae en la primera.
    act(() => irA("/equipo?tab=metodo#informe"));
    expect(boton(/¿Vas a por ella\?/)).toHaveAttribute("aria-pressed", "true");
  });

  it("en la personal quedan los pesos y el resumen: no hay equipo al que repartir tareas", async () => {
    const api = pintar({ organizacion: { ...ACME, is_personal: true } });
    expect(await screen.findByRole("link", { name: "Osakidetza" })).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Paradas" })).getAllByRole("button")).toHaveLength(2);
    expect(pedidas(api, "plantilla-tareas")).toEqual([]);
  });
});
