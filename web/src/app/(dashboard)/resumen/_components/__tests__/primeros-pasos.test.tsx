import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor, within } from "@testing-library/react";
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
  apiMutate: vi.fn(),
  fetchWithAuth: apiGet,
}));
vi.mock("@/lib/analytics", () => ({ primeraVez: () => false, registrarEvento: vi.fn() }));

import { ambitoIntroVista, marcarAmbitoIntroVista } from "@/components/onboarding/ambito-intro";
import { estaDescartado } from "@/components/onboarding/descarte";
import { registrarEvento } from "@/lib/analytics";
import { apiMutate } from "@/lib/api-client";
import { PrimerosPasos, usePasoPideElPerfil } from "../primeros-pasos";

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
  "/api/v1/empresas": { items: [{ empresa_id: 9, nombre_canonico: "Acme", nif_canonico: NIF }] },
  "/api/v1/competitive/empresas/9/adjudicaciones": {
    items: [{ tecnologia: "SAP,ERP", ccaa: "Madrid", organo_contratacion: "Ayuntamiento", cpv: "72210000" }],
  },
  "/api/v1/meta/filters": { tecnologia: ["SAP", "ERP"], ccaa: ["Madrid"] },
  "/api/v1/licitaciones/cursor": { items: [{ id_externo: "EXP/1", titulo: "Soporte de aplicaciones" }] },
  "/api/v1/analytics/scoring": { opportunities: [] },
  "/api/v1/watchlist/items": { items: [] },
};

const renderBanda = (props: React.ComponentProps<typeof PrimerosPasos> = {}) =>
  render(<PrimerosPasos {...props} />, { wrapper: conProveedores() });

const bandaVisible = () => screen.findByRole("heading", { name: "Primeros pasos" });

/** Las tres señales han resuelto: el progreso deja de tener incógnitas. */
const esperarResuelto = (hechos: number) => screen.findByText(`${hechos} de 3 hechos`);

function filaDe(titulo: string) {
  const fila = screen.getByText(titulo).closest("li");
  if (!fila) throw new Error(`sin fila para «${titulo}»`);
  return within(fila);
}

const rutasPedidas = () => apiGet.mock.calls.map(([path]) => path);
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

/** `findBy*` agota su ventana antes de rechazar: distingue «no sale» de «todavía no salió». */
const noApareceLaBanda = () =>
  expect(screen.findByRole("heading", { name: "Primeros pasos" }, { timeout: 400 })).rejects.toThrow();

beforeEach(() => {
  window.localStorage.clear();
  backend.respuestas = { ...CUENTA_NUEVA };
  backend.fallan.clear();
  backend.cuelgan.clear();
});

describe("PrimerosPasos", () => {
  it("con una cuenta recién creada saca los tres pasos, adónde va cada uno y qué gana el usuario", async () => {
    renderBanda();
    expect(await bandaVisible()).toBeInTheDocument();
    await esperarResuelto(0);

    for (const [titulo, destino] of [
      [CAPACIDAD, "/equipo?tab=organizacion#capacidad"],
      [ALERTA, "/mi-watchlist"],
      [OPORTUNIDAD, "/radar"],
    ]) {
      expect(screen.getByText(titulo).closest("a")).toHaveAttribute("href", destino);
    }
    expect(screen.getByText(/el checklist de cada pliego contesta «desconocido»/)).toBeInTheDocument();
    expect(screen.queryByText(/bienvenid/i)).not.toBeInTheDocument();
  });

  it("en la organización personal, el paso es crear una compartida: ahí no hay capacidad que completar", async () => {
    Object.assign(backend.respuestas, comoRol("owner", true));
    renderBanda({ sinPerfil: true });
    await esperarResuelto(0);

    expect(screen.queryByText(CAPACIDAD)).toBeNull();
    expect(screen.getByText(CREAR_ORGANIZACION).closest("a")).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#nueva-organizacion",
    );
    expect(filaDe(CREAR_ORGANIZACION).getByText(/^en ella declaras a qué se dedica/)).toBeInTheDocument();
    expect(rutasPedidas()).not.toContain(NIFS);
  });

  it("el botón sólido es solo el del primer paso pendiente", async () => {
    Object.assign(backend.respuestas, conPursuits(1));
    renderBanda();
    await esperarResuelto(1);
    expect(screen.getByText("Crear la alerta").className).toContain("bg-primary");
    expect(screen.getByText("Completar en Equipo").className).not.toContain("bg-primary");
  });

  it("CU-34: del NIF a una licitación y una alerta editable, sin guardar la identidad ni crear reglas", async () => {
    renderBanda();
    const campo = await screen.findByLabelText("Nombre o NIF de tu empresa", {}, { timeout: 5000 });
    expect(campo.compareDocumentPosition(screen.getByText(CAPACIDAD)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.change(campo, { target: { value: ` ${NIF} ` } });
    pulsar("Buscar empresa");
    fireEvent.click(await screen.findByRole("button", { name: /Acme/ }));
    expect(rutasPedidas().find((url) => url.startsWith("/api/v1/empresas?"))).toContain(`q=${NIF}`);
    fireEvent.click(await screen.findByRole("button", { name: "SAP" }));
    pulsar("Madrid");
    pulsar("Ayuntamiento");
    pulsar("CPV 7221");
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Tecnología" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: /ERP/ }));
    pulsar("Ver licitaciones");
    const seguir = await screen.findByRole("button", { name: "Seguir Soporte de aplicaciones" });
    const consulta = rutasPedidas().find((url) => url.startsWith("/api/v1/licitaciones/cursor?"));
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
    expect(apiMutate).not.toHaveBeenCalled();
    await waitFor(() => expect(seguir).toBeEnabled());
    vi.mocked(apiMutate).mockResolvedValueOnce({ id: 12, id_externo: "EXP/1" });
    fireEvent.click(seguir);
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/watchlist/items", { id_externo: "EXP/1" }),
    );
    expect(apiMutate).toHaveBeenCalledTimes(1);
  });

  it("permite elegir criterios a mano y rechazar la alerta aunque el histórico no responda", async () => {
    backend.fallan.add("/api/v1/competitive/empresas/9/adjudicaciones?limit=12&sort=fecha_desc");
    renderBanda();
    fireEvent.change(await screen.findByLabelText("Nombre o NIF de tu empresa"), { target: { value: "Acme" } });
    pulsar("Buscar empresa");
    fireEvent.click(await screen.findByRole("button", { name: /Acme/ }));
    await screen.findByText(/No se pudo consultar el histórico/);
    fireEvent.change(screen.getByLabelText("Palabra clave"), { target: { value: "Soporte" } });
    pulsar("Ver licitaciones");
    fireEvent.click(await screen.findByRole("button", { name: "Ahora no" }));
    expect(screen.getByText(/No se ha creado ninguna alerta/)).toBeInTheDocument();
    expect(apiMutate).not.toHaveBeenCalled();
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
    renderBanda();
    await esperarResuelto(estado === "hecho" ? 1 : 0);

    expect(filaDe(titulo).getByText(estado)).toBeInTheDocument();
    // Solo se enlaza lo que falta por hacer.
    expect(filaDe(titulo).queryAllByRole("link")).toHaveLength(estado === "hecho" ? 0 : 1);
  });

  it("a quien no gestiona la organización no le pide los NIFs ni le da la capacidad por hecha", async () => {
    // La API solo los sirve a owner y admin: pedirlos como `member` es un 403 seguro.
    Object.assign(backend.respuestas, comoRol("member"), CAPACIDAD_COMPLETA);
    renderBanda();
    await screen.findByText("0 de 3 hechos · 1 sin comprobar");

    expect(filaDe(CAPACIDAD).getByText("sin comprobar")).toBeInTheDocument();
    expect(rutasPedidas()).not.toContain(NIFS);
  });

  it.each([
    ["mientras una query carga", "cuelgan", "comprobando"],
    ["si una query falla", "fallan", "sin comprobar"],
  ] as const)("%s no afirma que el paso esté pendiente ni lo enlaza", async (_caso, modo, estado) => {
    backend[modo].add(REGLAS);
    renderBanda();
    // La capacidad sí está acreditadamente pendiente, así que la banda se enciende.
    await screen.findByText("0 de 3 hechos · 1 sin comprobar");

    const fila = filaDe(ALERTA);
    expect(fila.getByText(estado)).toBeInTheDocument();
    expect(fila.queryByText("pendiente")).toBeNull();
    expect(fila.queryByRole("link")).toBeNull();
  });

  it("con todo hecho no se muestra nada", async () => {
    Object.assign(backend.respuestas, CAPACIDAD_COMPLETA, CON_NIF, conRegla(true), conPursuits(4));
    renderBanda();
    await waitFor(() => expect(rutasPedidas()).toContain(PURSUITS));
    await noApareceLaBanda();
  });

  it("no se enciende cuando todavía no se sabe nada de ningún paso", async () => {
    for (const ruta of [CAPACIDADES, REGLAS, PURSUITS]) backend.cuelgan.add(ruta);
    renderBanda();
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
    renderBanda({ onDescartar });
    await esperarResuelto(hechos);

    pulsar("Ocultar los primeros pasos");

    expect(screen.queryByRole("heading", { name: "Primeros pasos" })).not.toBeInTheDocument();
    expect(estaDescartado()).toBe(true);
    expect(onDescartar).toHaveBeenCalledTimes(1);
    expect(registrarEvento).toHaveBeenCalledWith("onboarding_ocultado", { progreso: String(hechos) });
  });

  it("descartada en este dispositivo, no vuelve ni pide los datos", async () => {
    window.localStorage.setItem("lsap:v1:onboarding-primeros-pasos-oculto", "true");
    renderBanda();
    await waitFor(() => expect(rutasPedidas()).toContain(ORGANIZACIONES));
    await noApareceLaBanda();

    for (const ruta of [CAPACIDADES, NIFS, REGLAS, PURSUITS]) expect(rutasPedidas()).not.toContain(ruta);
  });
});

/**
 * La vista monta una instancia arriba del todo y otra debajo de «Tu día», y solo
 * se pinta la que toca. Con algo sin comprobar no sube: sería afirmar una cuenta
 * vacía que puede no serlo.
 */
describe("PrimerosPasos · posición", () => {
  it.each([
    ["en una cuenta recién creada", "arriba", "abajo", () => {}],
    ["con un paso hecho", "abajo", "arriba", () => Object.assign(backend.respuestas, conRegla(true))],
    ["con un paso sin comprobar", "abajo", "arriba", () => backend.fallan.add(REGLAS)],
  ] as const)("%s va %s y no se repite %s", async (_caso, posicion, otra, preparar) => {
    preparar();
    renderBanda({ posicion });
    expect(await bandaVisible()).toBeInTheDocument();
    cleanup();

    renderBanda({ posicion: otra });
    await noApareceLaBanda();
  });

  /** La franja del marco se retira por CSS mirando este `data-slot` (`ambito-intro.tsx`). */
  const ambito = () => document.querySelector('[data-slot="ambito-en-pasos"]');

  it("arriba explica el ámbito en vez de la franja del marco, y «Ocultar» cierra las dos cosas", async () => {
    renderBanda({ posicion: "arriba" });
    await esperarResuelto(0);
    expect(ambito()).toHaveTextContent(/El ámbito filtra las pantallas que llevan su barra/);

    pulsar("Ocultar los primeros pasos");
    expect(ambitoIntroVista()).toBe(true);
  });

  it("mientras se comprueban los pasos, la franja espera, y sale si la banda no va arriba", async () => {
    Object.assign(backend.respuestas, conRegla(true));
    renderBanda({ posicion: "arriba" });
    expect(ambito()).not.toBeVisible();
    expect(ambito()).toBeEmptyDOMElement();

    await waitFor(() => expect(ambito()).toBeNull());
  });

  it("a quien ya cerró la explicación del ámbito no se la repite", async () => {
    marcarAmbitoIntroVista();
    renderBanda({ posicion: "arriba" });
    await esperarResuelto(0);
    expect(ambito()).toBeNull();
  });

  it("al pie no explica el ámbito ni lo da por visto: sigue la franja", async () => {
    Object.assign(backend.respuestas, conRegla(true));
    renderBanda({ posicion: "abajo" });
    await esperarResuelto(1);
    expect(ambito()).toBeNull();

    pulsar("Ocultar los primeros pasos");
    expect(ambitoIntroVista()).toBe(false);
  });

  it("sin saber a qué se dedica la empresa, lo pide el paso de la capacidad", async () => {
    renderBanda({ posicion: "arriba", sinPerfil: true });
    await esperarResuelto(0);
    expect(filaDe(CAPACIDAD).getByText(/la puntuación no mide si el trabajo encaja/)).toBeInTheDocument();
    expect(filaDe(CAPACIDAD).getByText(/el checklist de cada pliego contesta «desconocido»/)).toBeInTheDocument();
    expect(filaDe(ALERTA).queryByText(/la puntuación/)).toBeNull();
  });

  it.each([
    ["arriba y gestionando la organización", {}, 0, true],
    ["sin permiso para declararlo en la organización", comoRol("member"), 0, false],
    ["con la banda al pie", conRegla(true), 1, false],
  ])("¿sustituye el paso al aviso de «Para ti»?: %s", async (_caso, respuestas, hechos, esperado) => {
    Object.assign(backend.respuestas, respuestas);
    function Sonda() {
      return <output>{String(usePasoPideElPerfil())}</output>;
    }
    render(
      <>
        <PrimerosPasos />
        <Sonda />
      </>,
      { wrapper: conProveedores() },
    );
    await esperarResuelto(hechos);
    expect(screen.getByText(String(esperado), { selector: "output" })).toBeInTheDocument();
  });
});
