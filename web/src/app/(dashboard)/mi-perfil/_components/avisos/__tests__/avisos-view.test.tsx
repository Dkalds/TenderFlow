/** Mi perfil › Avisos (CU-19): qué interrumpe, qué espera al resumen y qué se queda en la app. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: "1" } }) }));

import type { NotificationPreference } from "@/lib/api-types";
import { useOrganizationStore } from "@/lib/organization-store";
import type { Entrega } from "../../../_lib/avisos";
import AvisosView from "../avisos-view";

const RUTA = "/api/v1/me/notification-preferences";
const MIEMBROS = [
  { user_id: 1, display_name: "Ana", status: "active" },
  { user_id: 2, display_name: "Marta Ruiz", status: "active" },
  { user_id: 3, display_name: "Baja", status: "disabled" },
];
let api: ReturnType<typeof apiDoble>;

function montar(query = "") {
  irA(`/mi-perfil?vista=avisos${query}`);
  render(<AvisosView />, { wrapper: conProveedores() });
}

const tarjeta = async (titulo: string) =>
  within((await screen.findByRole("heading", { name: titulo })).closest<HTMLElement>("[class*=rounded-xl]")!);
const enviado = (clave: string) => api.llamadas(clave).map(({ cuerpo }) => cuerpo);
/** Lo que la API contesta después de guardar. */
function guardado(entrega: Partial<Entrega>, correos: Record<string, NotificationPreference["frecuencia"]> = {}) {
  const antes = respuestaDeContrato(RUTA);
  const items = Object.entries(correos).map(([tipo, frecuencia]) => ({ tipo, canal: "email", frecuencia }));
  api.respuestas[`GET ${RUTA}`] = [200, { ...antes, items, entrega: { ...antes.entrega, ...entrega } }];
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-31T10:00:00") });
  useOrganizationStore.setState({ activeOrganizationId: 1 });
  const preferencias = respuestaDeContrato(RUTA);
  api = apiDoble({
    [`GET ${RUTA}`]: [200, preferencias],
    [`PUT ${RUTA}`]: [200, preferencias],
    [`PUT ${RUTA}/entrega`]: [200, preferencias.entrega],
    [`GET ${RUTA}/repaso`]: [200, respuestaDeContrato(`${RUTA}/repaso`)],
    "GET /api/v1/organizations": [200, respuestaDeContrato("/api/v1/organizations")],
    "GET /api/v1/organizations/1/members": [200, MIEMBROS],
    "GET /api/v1/watchlist/rules": [200, respuestaDeContrato("/api/v1/watchlist/rules")],
  });
});

afterEach(() => {
  vi.useRealTimers();
  useOrganizationStore.setState({ activeOrganizationId: null });
});

describe("lo que te habría llegado", () => {
  it("lo dice en la frase y da el dibujo como lista", async () => {
    montar();
    expect(await screen.findByRole("heading", { name: /1 aviso al momento.*2 más, en 1 correo/ })).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Al momento" })).getByText(/Bilbao, 87 puntos/)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Sin interrumpirte" })).getAllByRole("listitem")).toHaveLength(2);
    expect(within(screen.getByRole("list", { name: /Plazos/ })).getByText(/Valencia/)).toBeInTheDocument();
  });

  it("si no se pudo repasar, lo dice y los ajustes siguen", async () => {
    api.respuestas[`GET ${RUTA}/repaso`] = [500, {}];
    montar();
    expect(await screen.findByText("No se pudo repasar lo que te habría llegado")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Lo demás" })).toBeInTheDocument();
    // Sin repaso no se cuenta qué habría llegado.
    expect(screen.queryByText(/te habría llegado de tu perfil/)).not.toBeInTheDocument();
  });

  it("si no ha salido ninguna, lleva a donde se decide cuáles son", async () => {
    const vacio = { total: 0, al_momento: 0, en_resumen: 0, solo_en_la_app: 0, correos: 0, calientes: 0, avisos: [] };
    api.respuestas[`GET ${RUTA}/repaso`] = [200, { ...respuestaDeContrato(`${RUTA}/repaso`), ...vacio }];
    montar();
    expect(await screen.findByRole("link", { name: "Qué busco" })).toHaveAttribute("href", "/mi-perfil");
  });
});

describe("lo nuevo que es para ti", () => {
  it("guarda solo el correo que cambia", async () => {
    montar();
    const lo = await tarjeta("Lo nuevo que es para ti");
    // Con cuántas habrían sido.
    await waitFor(() => expect(lo.getByRole("radio", { name: "Solo las calientes 1" })).toBeChecked());
    guardado({}, { "perfil.nueva": "immediate" });
    fireEvent.click(lo.getByRole("radio", { name: /Todas/ }));
    expect(await lo.findByText("No queda nada para el resumen.")).toBeInTheDocument();
    await waitFor(() =>
      expect(enviado(`PUT ${RUTA}`)).toEqual([
        [{ tipo: "perfil.nueva", canal: "email", frecuencia: "immediate", organization_id: null }],
      ]),
    );
  });

  it("vuelve a preguntar qué habría llegado cuando el ajuste está guardado", async () => {
    montar();
    fireEvent.click((await tarjeta("Lo nuevo que es para ti")).getByRole("radio", { name: /Ninguna/ }));
    await waitFor(() => expect(api.llamadas(`GET ${RUTA}/repaso`)).toHaveLength(2));
  });
});

describe("lo demás", () => {
  it("agrupa los avisos y pinta lo fijado o, si nadie lo tocó, el defecto", async () => {
    montar();
    const lo = await tarjeta("Lo demás");
    expect(lo.queryByText("Lo nuevo que es para ti")).not.toBeInTheDocument();
    fireEvent.click(lo.getByRole("button", { name: /Tus oportunidades.*2 avisos, cada uno a su manera/ }));
    expect(lo.getByRole("combobox", { name: "Te asignan una oportunidad" })).toHaveTextContent("Al momento");
    expect(lo.getByRole("combobox", { name: "Te mencionan en un comentario" })).toHaveTextContent("En la app");
  });

  it("no ofrece una salida por la que ese aviso no sale", async () => {
    montar();
    const grupo = within((await tarjeta("Lo demás")).getByRole("radiogroup", { name: "Tu organización" }));
    expect(grupo.getAllByRole("radio")).toHaveLength(2);
    expect(grupo.getByRole("radio", { name: "Resumen" })).toBeChecked();
    expect(grupo.queryByRole("radio", { name: "En la app" })).not.toBeInTheDocument();
  });

  it("lleva el grupo entero de una vez y guarda solo lo que cambia", async () => {
    montar();
    const grupo = within((await tarjeta("Lo demás")).getByRole("radiogroup", { name: "Tus oportunidades" }));
    guardado({}, { "pursuit.assigned": "daily", "pursuit.mention": "daily" });
    fireEvent.click(grupo.getByRole("radio", { name: "Resumen" }));
    await waitFor(() => expect(grupo.getByRole("radio", { name: "Resumen" })).toBeChecked());
    await waitFor(() =>
      expect(enviado(`PUT ${RUTA}`)).toEqual([
        [
          { tipo: "pursuit.assigned", canal: "email", frecuencia: "daily", organization_id: null },
          { tipo: "pursuit.mention", canal: "email", frecuencia: "daily", organization_id: null },
        ],
      ]),
    );
  });

  it("cambia un aviso suelto sin tocar los de su grupo", async () => {
    montar();
    const lo = await tarjeta("Lo demás");
    fireEvent.click(lo.getByRole("button", { name: /Tus oportunidades/ }));
    fireEvent.click(lo.getByRole("combobox", { name: "Te asignan una oportunidad" }));
    fireEvent.click(await screen.findByRole("option", { name: "En la app" }));
    await waitFor(() =>
      expect(enviado(`PUT ${RUTA}`)).toEqual([
        [{ tipo: "pursuit.assigned", canal: "email", frecuencia: "off", organization_id: null }],
      ]),
    );
  });

  it("el envío del equipo va aparte y dice a quién afecta", async () => {
    montar();
    const lo = await tarjeta("Envíos de tu organización");
    expect(lo.getByText(/el envío es de todo el equipo/)).toBeInTheDocument();
    expect(lo.getAllByRole("switch")).toHaveLength(1);
    fireEvent.click(lo.getByRole("switch", { name: "Te mencionan en un comentario: envío del equipo" }));
    await waitFor(() =>
      expect(enviado(`PUT ${RUTA}`)).toEqual([
        [{ tipo: "pursuit.mention", canal: "webhook", frecuencia: "off", organization_id: null }],
      ]),
    );
  });
});

describe("cuándo", () => {
  it("quita un día del resumen sin perder lo demás", async () => {
    montar();
    const lo = await tarjeta("Resumen por correo");
    expect(lo.getByRole("button", { name: "Sábado" })).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(lo.getByRole("button", { name: "Viernes" }));
    await waitFor(() =>
      expect(enviado(`PUT ${RUTA}/entrega`)).toEqual([
        { resumen_dias: [1, 2, 3, 4], resumen_hora: 8, pausa_hasta: null, relevo_user_id: null },
      ]),
    );
  });

  it("cambia la hora", async () => {
    montar();
    fireEvent.click((await tarjeta("Resumen por correo")).getByRole("combobox", { name: "Hora del resumen" }));
    fireEvent.click(await screen.findByRole("option", { name: "14:00" }));
    await waitFor(() =>
      expect(enviado(`PUT ${RUTA}/entrega`)).toEqual([expect.objectContaining({ resumen_hora: 14 })]),
    );
  });

  it("envía uno de prueba y dice si salió, o por qué no", async () => {
    api.respuestas[`POST ${RUTA}/prueba`] = [200, { enviado: true }];
    montar();
    const lo = await tarjeta("Resumen por correo");
    fireEvent.click(lo.getByRole("button", { name: "Enviarme uno de prueba" }));
    expect(await lo.findByText("Enviado. Mira tu correo.")).toBeInTheDocument();
    api.respuestas[`POST ${RUTA}/prueba`] = [409, { detail: "No hay nada reciente que enseñar." }];
    fireEvent.click(lo.getByRole("button", { name: "Enviarme uno de prueba" }));
    expect(await lo.findByRole("alert")).toHaveTextContent("No hay nada reciente que enseñar.");
  });

  it("pausa una semana, elige relevo y al reanudar lo quita", async () => {
    montar();
    const lo = await tarjeta("Pausar");
    guardado({ pausa_hasta: "2027-01-07" });
    fireEvent.click(lo.getByRole("radio", { name: "Una semana" }));
    expect(await lo.findByText(/vuelven el 7 de enero/)).toBeInTheDocument();
    const relevo = within(await lo.findByRole("radiogroup", { name: "Quién recibe tus plazos" }));
    // Tú y quien sigue en el equipo: ni la baja, ni tu nombre otra vez.
    expect(relevo.getAllByRole("radio")).toHaveLength(2);
    guardado({ pausa_hasta: "2027-01-07", relevo_user_id: 2 });
    fireEvent.click(relevo.getByRole("radio", { name: /Marta Ruiz/ }));
    await waitFor(() => expect(relevo.getByRole("radio", { name: /Marta Ruiz/ })).toBeChecked());
    fireEvent.click(lo.getByRole("radio", { name: "Sin pausa" }));
    await waitFor(() =>
      expect(enviado(`PUT ${RUTA}/entrega`)).toEqual([
        expect.objectContaining({ pausa_hasta: "2027-01-07", relevo_user_id: null }),
        expect.objectContaining({ pausa_hasta: "2027-01-07", relevo_user_id: 2 }),
        expect.objectContaining({ pausa_hasta: null, relevo_user_id: null }),
      ]),
    );
  });
});

describe("tus alertas", () => {
  it("apaga una sin abrir su ficha", async () => {
    api.respuestas["PUT /api/v1/watchlist/rules/14"] = [200, {}];
    montar();
    const lo = await tarjeta("Alertas que has creado");
    fireEvent.click(await lo.findByRole("switch", { name: /SAP en ministerios/ }));
    await waitFor(() =>
      expect(enviado("PUT /api/v1/watchlist/rules/14")).toEqual([expect.objectContaining({ active: false })]),
    );
  });

  it("sin ninguna, dice para qué sirven y dónde se crean", async () => {
    api.respuestas["GET /api/v1/watchlist/rules"] = [200, { items: [] }];
    montar();
    const lo = await tarjeta("Alertas que has creado");
    expect(await lo.findByText(/Ninguna todavía/)).toBeInTheDocument();
    expect(lo.getByRole("link", { name: /Mi Watchlist/ })).toBeInTheDocument();
  });
});

it("confirma la baja a quien llega desde el correo y limpia la URL", async () => {
  montar("&baja=1");
  expect(await screen.findByText("Ya no recibirás ese correo")).toBeInTheDocument();
  await waitFor(() => expect(window.location.search).toBe("?vista=avisos"));
  expect(screen.getByText("Ya no recibirás ese correo")).toBeInTheDocument();
});
