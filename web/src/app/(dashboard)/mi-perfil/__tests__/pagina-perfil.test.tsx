import { beforeEach, describe, expect, it, vi } from "vitest";
import { createEvent, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

/**
 * La página entera: un solo formulario y una sola acción de guardar, nada que
 * se borre a un clic ni se pierda sin avisar, el efecto a la vista antes de
 * guardar, y un evento de activación que no lleva nada del perfil.
 *
 * `primeraVez` se deja real (solo se dobla `registrarEvento`): lo que separa
 * activación de reajuste es su sello en `localStorage`.
 */

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth: vi.fn(),
  apiMutate: vi.fn(),
  apiGet: vi.fn(),
}));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 7,
  useOrganizations: () => ({ data: [{ id: 7, name: "Equipo", role: "member" }] }),
}));

import { registrarEvento } from "@/lib/analytics";
import { ApiError, apiGet, apiMutate, fetchWithAuth } from "@/lib/api-client";
import { respuestaDeContrato } from "@/test/contrato";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { RETRASO_VISTA_PREVIA_MS } from "../_hooks/use-vista-previa";
import MiPerfilPage from "../page";

const pedir = vi.mocked(fetchWithAuth);
const mutar = vi.mocked(apiMutate);
const propuesta = vi.mocked(apiGet);

const SIN_PROPUESTA = respuestaDeContrato("/api/v1/pursuits/weights-proposal");
const PROPUESTA_LISTA = {
  ...SIN_PROPUESTA,
  estado: "propuesta",
  fuente: "cierres",
  dimensiones: [
    { dimension: "importe", peso_actual: 20, peso_propuesto: 24, media_ganadas: 71, media_perdidas: 52, delta: 19 },
  ],
};

const PREVIA = {
  total_scored: 31,
  afinidad_origen: "perfil",
  opportunities: [
    {
      id_externo: "L1",
      titulo: "Mantenimiento de SAP S/4HANA",
      organo_contratacion: "Ayuntamiento de Vigo",
      importe: 250_000,
      fecha_limite: "2026-11-20",
      score: 82,
      band: "Caliente",
      posicion: 1,
      score_actual: 64,
      posicion_actual: 2,
    },
    {
      id_externo: "L2",
      titulo: "Suministro de licencias",
      organo_contratacion: "Diputación de Lugo",
      importe: 90_000,
      fecha_limite: "2026-11-25",
      score: 61,
      band: "Atractiva",
      posicion: 2,
      score_actual: 70,
      posicion_actual: 1,
    },
  ],
  salen: [],
};

const PERFIL_PROPIO = {
  weights: { importe: 25, plazo: 10, competencia: 20, margen: 20, afinidad: 15, senal_tecnica: 10 },
  afinidad_keywords: ["sap"],
  cpvs: ["72000000"],
  importe_min: 1000,
  visibility: "private",
  inherited: false,
  updated_at: "2026-09-06T16:57:21+00:00",
};

/** Lo que contesta cada ruta. `perfil` es el guardado ({} si no hay); con `null`, su GET falla. */
function servir(perfil: Record<string, unknown> | null) {
  pedir.mockImplementation(async (url: string) => {
    if (url.startsWith("/api/v1/me/profile/preview")) return PREVIA;
    if (url.startsWith("/api/v1/me/profile")) {
      if (perfil === null) throw new ApiError(503, "caída");
      return perfil;
    }
    if (url.endsWith("/settings")) {
      return { organization_id: 7, tecnologias: ["SAP", "ORACLE"], tecnologias_disponibles: ["ORACLE", "SAP"] };
    }
    if (url.startsWith("/api/v1/meta/filters")) {
      return { cpv_nombres: [{ codigo: "72000000", nombre: "Servicios TI: consultoría, desarrollo, internet" }] };
    }
    return {};
  });
}

const renderPagina = () => render(<MiPerfilPage />, { wrapper: conProveedores() });
const guardarBoton = () => screen.findByText("Guardar perfil");
const guardar = async () => fireEvent.click(await guardarBoton());
const ensuciar = () => fireEvent.change(screen.getByLabelText("Mínimo (€)"), { target: { value: "50000" } });
const cargado = () => waitFor(() => expect(screen.getByLabelText("Mínimo (€)")).toHaveValue("1000"));
const guardado = (cuerpo: Record<string, unknown>) =>
  waitFor(() => expect(mutar).toHaveBeenCalledWith("PUT", "/api/v1/me/profile", expect.objectContaining(cuerpo)));

beforeEach(() => {
  irA("/mi-perfil");
  window.localStorage.clear();
  mutar.mockResolvedValue({});
  propuesta.mockResolvedValue(SIN_PROPUESTA);
  servir({});
});

describe("Mi perfil · qué hay en la página", () => {
  it("pregunta primero qué te interesa, con los CPV por su nombre, y después cuánto pesa", async () => {
    servir(PERFIL_PROPIO);
    renderPagina();

    expect(
      await screen.findByRole("button", { name: "Quitar 72000000, Servicios TI: consultoría, desarrollo, internet" }),
    ).toBeInTheDocument();
    const titulos = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(titulos).toContain("Qué te interesa");
    expect(titulos.indexOf("Qué te interesa")).toBeLessThan(titulos.indexOf("Cuánto pesa cada criterio"));
  });

  it("no edita ajustes de la organización ni borra la cuenta: enlaza a donde viven", async () => {
    renderPagina();
    await guardarBoton();

    expect(screen.queryByText("Tecnologías de tu organización")).not.toBeInTheDocument();
    expect(screen.queryByText("Informe semanal por correo")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Eliminar mis datos/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Guardar/ })).toHaveLength(1);

    expect(screen.getByRole("link", { name: /Equipo › Organización/ })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#tecnologias",
    );
    expect(screen.getByRole("link", { name: /Ajustes › Privacidad/ })).toHaveAttribute(
      "href",
      "/ajustes?vista=privacidad",
    );
    // Lo que la organización decidió sigue a la vista, en lectura.
    expect(await screen.findByText("SAP, Oracle")).toBeInTheDocument();
  });

  it("un perfil heredado dice de quién es, y el propio que nace de él es privado", async () => {
    servir({ ...PERFIL_PROPIO, visibility: "organization", inherited: true });
    renderPagina();
    await cargado();

    expect(screen.getByText("Estás usando el perfil compartido de tu organización")).toBeInTheDocument();
    expect(screen.getByText(/Al guardar creas tu propio perfil/)).toBeInTheDocument();
    // No es suyo: no hay nada que eliminar.
    expect(screen.queryByRole("button", { name: "Eliminar perfil" })).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Compartir perfil con la organización" })).not.toBeChecked();

    ensuciar();
    await guardar();
    await guardado({ visibility: "private", importe_min: 50000 });
  });
});

describe("Mi perfil · guardar", () => {
  it("la primera vez cuenta como activación; la segunda, como reajuste", async () => {
    const { unmount } = renderPagina();
    await guardarBoton();
    ensuciar();
    await guardar();
    // Sin tocar los pesos, no se copian al perfil.
    await guardado({ organization_id: 7, visibility: "private", weights: null, importe_min: 50000 });
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("perfil_configurado", { primera_vez: "si" }));

    unmount();
    renderPagina();
    await guardarBoton();
    ensuciar();
    await guardar();
    await waitFor(() => expect(registrarEvento).toHaveBeenLastCalledWith("perfil_configurado", { primera_vez: "no" }));
  });

  it("pegar varias palabras clave las añade una a una, y no viajan en la métrica", async () => {
    renderPagina();
    await guardarBoton();

    const campo = screen.getByLabelText("Nueva palabra clave de afinidad");
    fireEvent.change(campo, { target: { value: "SAP, s/4hana; abap, sap" } });
    fireEvent.keyDown(campo, { key: "Enter" });

    for (const palabra of ["sap", "s/4hana", "abap"]) {
      expect(screen.getByRole("button", { name: `Quitar ${palabra}` })).toBeInTheDocument();
    }
    await guardar();
    await guardado({ afinidad_keywords: ["sap", "s/4hana", "abap"] });
    // Son la estrategia comercial de quien las pone: se fija la forma exacta de lo que se mide.
    await waitFor(() => expect(registrarEvento).toHaveBeenCalled());
    expect(Object.keys(vi.mocked(registrarEvento).mock.calls[0][1])).toEqual(["primera_vez"]);
  });

  it("un guardado fallido no cuenta como activación", async () => {
    mutar.mockRejectedValue(new Error("500"));
    renderPagina();
    await guardarBoton();
    ensuciar();
    await guardar();

    await waitFor(() => expect(mutar).toHaveBeenCalled());
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it("un rango al revés no se guarda y el error va bajo el máximo", async () => {
    servir({ importe_min: 1000, visibility: "organization" });
    renderPagina();
    await cargado();

    const maximo = screen.getByLabelText("Máximo (€)");
    fireEvent.change(maximo, { target: { value: "500" } });
    await guardar();

    const error = await screen.findByText("El máximo no puede ser menor que el mínimo.");
    expect(error).toHaveAttribute("id", "mp-importe-max-error");
    expect(maximo).toHaveAttribute("aria-invalid", "true");
    expect(maximo).toHaveAttribute("aria-describedby", "mp-importe-max-error");
    expect(mutar).not.toHaveBeenCalled();

    // Corregido, revalida al escribir y guarda con las claves del DTO.
    fireEvent.change(maximo, { target: { value: "450.000" } });
    await waitFor(() => expect(maximo).not.toHaveAttribute("aria-invalid"));
    // El eco bajo el campo dice lo que se va a guardar.
    expect(screen.getByText(/^450\.000\s€$/)).toBeInTheDocument();
    await guardar();
    await guardado({ importe_min: 1000, importe_max: 450000, visibility: "organization" });
  });
});

describe("Mi perfil · nada se pierde ni se borra sin avisar", () => {
  it("si el perfil no carga no hay formulario que guardar encima, y reintentar lo trae", async () => {
    // El PUT reemplaza el perfil entero: con el formulario a la vista, guardar borraría lo que no llegó.
    servir(null);
    renderPagina();

    expect(await screen.findByText("No se pudo cargar tu perfil")).toBeInTheDocument();
    expect(screen.queryByText("Guardar perfil")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Nueva palabra clave de afinidad")).not.toBeInTheDocument();
    // Tampoco se previsualiza un perfil que no es el suyo; la vista previa
    // espera antes de pedir, así que se comprueba pasado ese retraso.
    await new Promise((resolver) => setTimeout(resolver, RETRASO_VISTA_PREVIA_MS + 200));
    expect(pedir.mock.calls.some(([url]) => String(url).includes("/preview"))).toBe(false);

    servir(PERFIL_PROPIO);
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await cargado();
    expect(await guardarBoton()).toBeDisabled();
  });

  it("si falla el refresco tras aplicar una propuesta, no se guarda sobre los pesos viejos", async () => {
    propuesta.mockResolvedValue(PROPUESTA_LISTA);
    servir(PERFIL_PROPIO);
    renderPagina();
    const aplicar = await screen.findByRole("button", { name: "Aplicar la propuesta" });

    // La propuesta se escribe en el servidor, pero el GET que la traería falla.
    servir(null);
    fireEvent.click(aplicar);
    fireEvent.click(await screen.findByRole("button", { name: /¿Aplicar estos pesos/ }));

    expect(await screen.findByText("No se pudo actualizar tu perfil")).toBeInTheDocument();
    ensuciar();
    expect(await screen.findByText("Vuelve a cargar tu perfil para poder guardar.")).toBeInTheDocument();
    expect(await guardarBoton()).toBeDisabled();

    servir(PERFIL_PROPIO);
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(screen.queryByText("No se pudo actualizar tu perfil")).not.toBeInTheDocument());
    expect(await guardarBoton()).toBeEnabled();
  });

  it("eliminar el perfil pide confirmación", async () => {
    servir(PERFIL_PROPIO);
    renderPagina();

    fireEvent.click(await screen.findByRole("button", { name: "Eliminar perfil" }));
    expect(mutar).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Sí, eliminar" }));
    await waitFor(() => expect(mutar).toHaveBeenCalledWith("DELETE", "/api/v1/me/profile?organization_id=7"));
  });

  it("con cambios sin guardar no se puede aplicar la propuesta de pesos", async () => {
    propuesta.mockResolvedValue(PROPUESTA_LISTA);
    renderPagina();
    const aplicar = await screen.findByRole("button", { name: "Aplicar la propuesta" });
    expect(aplicar).not.toBeDisabled();

    ensuciar();

    await waitFor(() => expect(aplicar).toBeDisabled());
    expect(screen.getByText(/Guarda o descarta antes tus cambios/)).toBeInTheDocument();
  });

  it("lo que llega del servidor no cuenta como cambio, y descartar vuelve a ello", async () => {
    servir(PERFIL_PROPIO);
    renderPagina();
    await cargado();
    expect(await guardarBoton()).toBeDisabled();

    ensuciar();
    // Por texto y no por `role=status`: el esqueleto de la vista previa también lo es.
    expect(await screen.findByText("Cambios sin guardar")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Descartar" }));

    await cargado();
    expect(await guardarBoton()).toBeDisabled();
    expect(mutar).not.toHaveBeenCalled();
  });

  it("salir por un enlace de la consola con cambios se para a preguntar", async () => {
    renderPagina();
    await guardarBoton();
    ensuciar();
    await screen.findByText("Cambios sin guardar");

    const enlace = screen.getByRole("link", { name: /Equipo › Organización/ });
    const clic = createEvent.click(enlace, { button: 0 });
    fireEvent(enlace, clic);

    expect(clic.defaultPrevented).toBe(true);
    expect(await screen.findByRole("dialog", { name: "Tienes cambios sin guardar" })).toBeInTheDocument();
  });
});

describe("Mi perfil · vista previa del Radar", () => {
  const previas = () => pedir.mock.calls.filter(([url]) => String(url).startsWith("/api/v1/me/profile/preview"));
  const cuerpo = (n: number) => JSON.parse(String(previas()[n][1]?.body));

  it("enseña cómo quedaría el Radar con lo que hay en pantalla, sin guardarlo", async () => {
    servir(PERFIL_PROPIO);
    renderPagina();

    const panel = await screen.findByRole("complementary", { name: "Vista previa del Radar" });
    expect(await within(panel).findByText("Mantenimiento de SAP S/4HANA", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(within(panel).getByText("sube 1 puesto")).toBeInTheDocument();

    // Una sola, con el perfil guardado y no con los valores por defecto, y sin
    // escribir nada: ni PUT ni la visibilidad, que no cambia el orden.
    expect(previas()).toHaveLength(1);
    expect(previas()[0][1]).toMatchObject({ method: "POST" });
    expect(cuerpo(0)).toMatchObject({
      weights: expect.objectContaining({ importe: 25, afinidad: 15 }),
      afinidad_keywords: ["sap"],
      cpvs: ["72000000"],
      importe_min: 1000,
      importe_max: null,
      organization_id: 7,
    });
    expect(cuerpo(0)).not.toHaveProperty("visibility");
    expect(mutar).not.toHaveBeenCalled();
  });

  it("un cambio vuelve a pedirla con el valor nuevo, y guardarlo también", async () => {
    servir(PERFIL_PROPIO);
    renderPagina();
    await waitFor(() => expect(previas()).toHaveLength(1), { timeout: 3000 });

    ensuciar();
    await waitFor(() => expect(previas()).toHaveLength(2), { timeout: 3000 });
    expect(cuerpo(1).importe_min).toBe(50000);
    await guardar();

    // El cuerpo es el mismo que el de la prueba, pero lo guardado ya no: sin
    // volver a preguntar, la lista seguiría diciendo «sube 6 puestos» sobre
    // un perfil que ya es el vigente.
    await waitFor(() => expect(previas()).toHaveLength(3), { timeout: 3000 });
    expect(previas()[2][1]?.body).toBe(previas()[1][1]?.body);
  });
});
