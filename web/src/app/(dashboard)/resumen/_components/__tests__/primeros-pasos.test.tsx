import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

/**
 * CU-34. La banda de primeros pasos solo vale si se apaga sola: el estado viene
 * del servidor y ningún estado intermedio se lee como una carencia del usuario.
 *
 * Se dobla el cliente entero y se responde por ruta: así se ejercita también el
 * gateo por `organizations` y las tres señales a la vez.
 */

const { backend, apiGet } = vi.hoisted(() => {
  const backend = {
    /** Respuesta por ruta, sin su query string. */
    respuestas: {} as Record<string, unknown>,
    /** Rutas que fallan («no se puede comprobar») y que nunca resuelven («cargando»). */
    fallan: new Set<string>(),
    cuelgan: new Set<string>(),
  };
  const apiGet = vi.fn((path: string) => {
    if (backend.cuelgan.has(path)) return new Promise(() => {});
    if (backend.fallan.has(path)) return Promise.reject(new Error("boom"));
    const ruta = path.split("?")[0];
    if (ruta in backend.respuestas) return Promise.resolve(backend.respuestas[ruta]);
    return Promise.reject(new Error(`ruta no doblada: ${path}`));
  });
  return { backend, apiGet };
});

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiGet,
  fetchWithAuth: apiGet,
}));
vi.mock("@/lib/analytics", () => ({ primeraVez: () => false, registrarEvento: vi.fn() }));

import { estaDescartado } from "@/components/onboarding/descarte";
import { registrarEvento } from "@/lib/analytics";
import { useOrganizationStore } from "@/lib/organization-store";
import { PrimerosPasos, usePrimerosPasos } from "../primeros-pasos";

const ORGANIZACIONES = "/api/v1/organizations";
const CAPACIDADES = "/api/v1/organizations/1/capabilities";
const NIFS = "/api/v1/organizations/1/nifs";
const REGLAS = "/api/v1/watchlist/rules";
const PURSUITS = "/api/v1/pursuits";

const CAPACIDAD = "Completa la capacidad de tu organización";
const CREAR_ORGANIZACION = "Crea tu organización";
const ALERTA = "Crea tu primera alerta";
const OPORTUNIDAD = "Abre tu primera oportunidad";

const incompletos = (...campos_incompletos: string[]) => ({ organization_id: 1, campos_incompletos });
/** Referencias y perfiles de equipo no los exige el paso. */
const CAPACIDAD_COMPLETA = { [CAPACIDADES]: incompletos("referencias", "perfiles_equipo") };
const NIF = "B12345678"; // pragma: allowlist secret
const CON_NIF = {
  [NIFS]: {
    organization_id: 1,
    nifs: [{ id: 1, nif: NIF, razon_social: "Acme", principal: true, created_at: "2026-10-01T00:00:00Z" }],
  },
};
const conRegla = (active: boolean) => ({
  [REGLAS]: { items: [{ id: 1, active, email: null, frequency: "daily", match_count: 3 }] },
});
const conPursuits = (total: number) => ({
  [PURSUITS]: { items: [], total, limit: 50, offset: 0, organization_id: 1 },
});
const comoRol = (role: string, is_personal = false) => ({
  [ORGANIZACIONES]: [{ id: 1, name: "Acme", role, is_personal }],
});

/** La cuenta recién creada: nada declarado, nada abierto. */
const CUENTA_NUEVA = {
  ...comoRol("owner"),
  ...conPursuits(0),
  [CAPACIDADES]: incompletos("certificaciones", "facturacion", "referencias", "perfiles_equipo"),
  [NIFS]: { organization_id: 1, nifs: [] },
  [REGLAS]: { items: [] },
};

/** Lo que hace la vista con los pasos: decidir dónde van y pintarlos si toca. */
function Pantalla({ onDescartar = () => {} }: { onDescartar?: () => void }) {
  const { banda, comprobando, enLugarDePuertas, preguntarNif } = usePrimerosPasos();
  return (
    <>
      <span data-testid="nif">{preguntarNif ? "sí" : "no"}</span>
      <output>{comprobando ? "las puertas esperan" : enLugarDePuertas ? "sin puertas" : "con puertas"}</output>
      {banda && <PrimerosPasos {...banda} onDescartar={onDescartar} />}
    </>
  );
}
const pintar = (onDescartar?: () => void) =>
  render(<Pantalla onDescartar={onDescartar} />, { wrapper: conProveedores() });

/** Las tres señales han resuelto: el progreso deja de tener incógnitas. */
const esperarResuelto = (hechos: number) => screen.findByText(`${hechos} de 3 hechos`);

function filaDe(titulo: string) {
  const fila = screen.getByText(titulo).closest("li");
  if (!fila) throw new Error(`sin fila para «${titulo}»`);
  return within(fila);
}

const rutasPedidas = () => apiGet.mock.calls.map(([path]) => path);
const pulsarOcultar = () => fireEvent.click(screen.getByRole("button", { name: "Ocultar los primeros pasos" }));

/** `findBy*` agota su ventana antes de rechazar: distingue «no sale» de «todavía no salió». */
const noApareceLaBanda = () =>
  expect(screen.findByRole("heading", { name: "Primeros pasos" }, { timeout: 400 })).rejects.toThrow();

beforeEach(() => {
  window.localStorage.clear();
  useOrganizationStore.setState({ activeOrganizationId: null, ultimaPorDefecto: undefined });
  backend.respuestas = { ...CUENTA_NUEVA };
  backend.fallan.clear();
  backend.cuelgan.clear();
});

describe("PrimerosPasos", () => {
  it("con una cuenta recién creada saca los tres pasos, para qué sirve cada uno y adónde lleva", async () => {
    pintar();
    await esperarResuelto(0);
    expect(screen.getByRole("region", { name: "Primeros pasos" })).toBeInTheDocument();

    for (const [titulo, gana, destino, href] of [
      [
        OPORTUNIDAD,
        "buscando por el nombre de tu empresa",
        "Equipo",
        "/equipo?tab=organizacion#encuentra-licitaciones",
      ],
      [ALERTA, "con lo que quieres recibir y cuándo", "Mi Watchlist", "/mi-watchlist"],
      [CAPACIDAD, "para saber si cumples lo que pide cada pliego", "Equipo", "/equipo?tab=organizacion#capacidad"],
    ]) {
      const paso = filaDe(titulo).getByRole("link");
      expect(paso).toHaveAttribute("href", href);
      expect(paso).toHaveTextContent(gana);
      expect(within(paso).getByText(destino)).toBeInTheDocument();
    }
    expect(screen.queryByText(/bienvenid/i)).not.toBeInTheDocument();
  });

  it("en la organización personal, el paso es crear una compartida: ahí no hay capacidad que completar", async () => {
    Object.assign(backend.respuestas, comoRol("owner", true));
    pintar();
    await esperarResuelto(0);

    expect(screen.queryByText(CAPACIDAD)).toBeNull();
    expect(filaDe(CREAR_ORGANIZACION).getByRole("link")).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#nueva-organizacion",
    );
    expect(rutasPedidas()).not.toContain(NIFS);
  });

  it.each<[string, object, string, "hecho" | "pendiente"]>([
    ["capacidad con certificaciones, facturación y NIF", { ...CAPACIDAD_COMPLETA, ...CON_NIF }, CAPACIDAD, "hecho"],
    ["capacidad sin NIF, con el perfil completo", CAPACIDAD_COMPLETA, CAPACIDAD, "pendiente"],
    [
      "capacidad con NIF, sin facturación",
      { ...CON_NIF, [CAPACIDADES]: incompletos("facturacion") },
      CAPACIDAD,
      "pendiente",
    ],
    // Lo que falta del perfil sí puede leerlo quien no gestiona la organización.
    ["capacidad incompleta vista por un miembro", comoRol("member"), CAPACIDAD, "pendiente"],
    ["alerta pausada: ya está creada", conRegla(false), ALERTA, "hecho"],
    ["una oportunidad abierta", conPursuits(1), OPORTUNIDAD, "hecho"],
  ])("%s", async (_caso, respuestas, titulo, estado) => {
    Object.assign(backend.respuestas, respuestas);
    pintar();
    await esperarResuelto(estado === "hecho" ? 1 : 0);

    // El estado va en texto y no solo en la figura.
    expect(filaDe(titulo).getByText(new RegExp(`^(, )?${estado}$`))).toBeInTheDocument();
    // Solo se enlaza lo que falta por hacer.
    expect(filaDe(titulo).queryAllByRole("link")).toHaveLength(estado === "hecho" ? 0 : 1);
  });

  it("a quien no gestiona la organización no le pide los NIFs ni le da la capacidad por hecha", async () => {
    // La API solo los sirve a owner y admin: pedirlos como `member` es un 403 seguro.
    Object.assign(backend.respuestas, comoRol("member"), CAPACIDAD_COMPLETA);
    pintar();
    await screen.findByText("0 de 3 hechos · 1 sin comprobar");

    expect(filaDe(CAPACIDAD).getByText("sin comprobar")).toBeInTheDocument();
    expect(rutasPedidas()).not.toContain(NIFS);
  });

  it.each([
    ["mientras una query carga", "cuelgan", "comprobando"],
    ["si una query falla", "fallan", "sin comprobar"],
  ] as const)("%s no afirma que el paso esté pendiente ni lo enlaza", async (_caso, modo, estado) => {
    backend[modo].add(REGLAS);
    pintar();
    // La capacidad sí está acreditadamente pendiente, así que la banda se enciende.
    await screen.findByText("0 de 3 hechos · 1 sin comprobar");

    const fila = filaDe(ALERTA);
    expect(fila.getByText(estado)).toBeInTheDocument();
    expect(fila.queryByText(/pendiente/)).toBeNull();
    expect(fila.queryByRole("link")).toBeNull();
  });

  it("con todo hecho no se muestra nada", async () => {
    Object.assign(backend.respuestas, CAPACIDAD_COMPLETA, CON_NIF, conRegla(true), conPursuits(4));
    pintar();
    await waitFor(() => expect(rutasPedidas()).toContain(PURSUITS));
    await noApareceLaBanda();
  });

  it("no se enciende cuando todavía no se sabe nada de ningún paso", async () => {
    for (const ruta of [CAPACIDADES, REGLAS, PURSUITS]) backend.cuelgan.add(ruta);
    pintar();
    await waitFor(() => expect(rutasPedidas()).toContain(PURSUITS));
    await noApareceLaBanda();
  });

  // El progreso distingue el rechazo de entrada del abandono con trabajo hecho.
  it.each([
    [0, {}],
    [1, conRegla(true)],
  ])("«Ocultar» con %i hechos retira la banda, lo recuerda, avisa para el foco y lo mide", async (hechos, extra) => {
    Object.assign(backend.respuestas, extra);
    const onDescartar = vi.fn();
    pintar(onDescartar);
    await esperarResuelto(hechos);

    pulsarOcultar();

    expect(screen.queryByRole("heading", { name: "Primeros pasos" })).not.toBeInTheDocument();
    expect(estaDescartado()).toBe(true);
    expect(onDescartar).toHaveBeenCalledTimes(1);
    expect(registrarEvento).toHaveBeenCalledWith("onboarding_ocultado", { progreso: String(hechos) });
  });

  it("descartada en este dispositivo, no vuelve ni pide los datos", async () => {
    window.localStorage.setItem("lsap:v1:onboarding-primeros-pasos-oculto", "true");
    pintar();
    await waitFor(() => expect(rutasPedidas()).toContain(ORGANIZACIONES));
    await noApareceLaBanda();

    for (const ruta of [CAPACIDADES, NIFS, REGLAS, PURSUITS]) expect(rutasPedidas()).not.toContain(ruta);
  });
});

/**
 * El NIF solo se le pregunta a quien entra sin empresa y sin nada hecho: con algo
 * hecho, con otra organización o sin saberlo, la pantalla es la de siempre.
 */
describe("a quién se le pregunta el NIF", () => {
  const PERSONAL = comoRol("owner", true);
  const equipo = { id: 2, name: "Acme", role: "member", is_personal: false };
  const pregunta = () => screen.getByTestId("nif").textContent;

  it("a una cuenta vacía con solo su espacio personal", async () => {
    Object.assign(backend.respuestas, PERSONAL);
    pintar();
    await esperarResuelto(0);
    expect(pregunta()).toBe("sí");
  });

  it.each<[string, object, string]>([
    ["una oportunidad", { ...PERSONAL, ...conPursuits(1) }, "1 de 3 hechos"],
    ["una alerta", { ...PERSONAL, ...conRegla(true) }, "1 de 3 hechos"],
    // Con la personal elegida: es la que se está mirando, y aun así ya tiene empresa.
    ["otra organización", { [ORGANIZACIONES]: [...PERSONAL[ORGANIZACIONES], equipo] }, "0 de 3 hechos"],
  ])("no, con %s", async (_caso, respuestas, progreso) => {
    useOrganizationStore.setState({ activeOrganizationId: 1 });
    Object.assign(backend.respuestas, respuestas);
    pintar();
    await screen.findByText(progreso);
    expect(pregunta()).toBe("no");
  });

  it.each(["cuelgan", "fallan"] as const)("no, si las alertas %s: no se sabe si está vacía", async (modo) => {
    Object.assign(backend.respuestas, PERSONAL);
    backend[modo].add(REGLAS);
    pintar();
    await screen.findByText("0 de 3 hechos · 1 sin comprobar");
    expect(pregunta()).toBe("no");
  });

  it("no, si ya dijo «Ahora no» en este navegador", async () => {
    window.localStorage.setItem("lsap:v1:onboarding-nif-oculto", "true");
    Object.assign(backend.respuestas, PERSONAL);
    pintar();
    await esperarResuelto(0);
    expect(pregunta()).toBe("no");
  });
});

/**
 * A una cuenta vacía las puertas solo le enseñarían ceros, y los pasos ocupan su
 * sitio. Con algo hecho o sin comprobar no: sería afirmar una cuenta vacía que
 * puede no serlo.
 */
describe("dónde van los primeros pasos", () => {
  const sitio = () => screen.getByRole("status");

  it.each<[string, () => void, string, string]>([
    ["en una cuenta recién creada, en lugar de las puertas", () => {}, "0 de 3 hechos", "sin puertas"],
    [
      "con un paso hecho, debajo",
      () => Object.assign(backend.respuestas, conRegla(true)),
      "1 de 3 hechos",
      "con puertas",
    ],
    [
      "con un paso que no se pudo comprobar, debajo",
      () => backend.fallan.add(REGLAS),
      "0 de 3 hechos · 1 sin comprobar",
      "con puertas",
    ],
  ])("%s", async (_caso, preparar, progreso, esperado) => {
    preparar();
    pintar();
    await screen.findByText(progreso);
    expect(sitio()).toHaveTextContent(esperado);
  });

  it("mientras puede ser una cuenta vacía las puertas esperan, para no salir y quitarse", async () => {
    backend.cuelgan.add(REGLAS);
    pintar();
    await screen.findByText("0 de 3 hechos · 1 sin comprobar");
    expect(sitio()).toHaveTextContent("las puertas esperan");
  });

  it("ocultos, vuelven las puertas", async () => {
    pintar();
    await esperarResuelto(0);
    pulsarOcultar();
    expect(sitio()).toHaveTextContent("con puertas");
  });
});
