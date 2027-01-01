/**
 * Competencia › Empresas y › Revisión, montadas por la página del espacio: qué
 * piden al servidor y qué enseñan sin que se lo pidan. El orden y la página
 * viajan en la petición, la ficha entra con la primera empresa y es de identidad
 * (el análisis está en la de Competencia), y la cola es de administradores.
 */
import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth, apiMutate, setView, estado } = vi.hoisted(() => ({
  fetchWithAuth: vi.fn(),
  apiMutate: vi.fn().mockResolvedValue({}),
  setView: vi.fn(),
  estado: { vista: "empresas", admin: true, sesionCargando: false },
}));

vi.mock("@/lib/api-client", () => ({
  fetchWithAuth,
  apiMutate,
  ApiError: class ApiError extends Error {},
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn() }),
}));
vi.mock("@/lib/toast", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));
vi.mock("@/lib/auth", () => ({
  useSession: () => ({
    isAdmin: estado.admin && !estado.sesionCargando,
    isLoading: estado.sesionCargando,
  }),
}));
// Del shell interesa lo que la página le pasa y el `?vista=` que decide qué cuerpo se monta.
vi.mock("@/components/layout/space-shell", () => ({
  useSpaceView: () => ({ view: estado.vista, setView }),
  SpaceShell: ({
    children,
    actions,
    viewBadges,
    bleed,
  }: {
    children: React.ReactNode;
    actions?: React.ReactNode;
    viewBadges?: Record<string, React.ReactNode>;
    bleed?: boolean;
  }) => (
    <div data-bleed={bleed ? "si" : "no"} data-testid="espacio">
      <span data-testid="contador-revision">{viewBadges?.revision}</span>
      {actions}
      {children}
    </div>
  ),
}));
// Las vistas de análisis tienen sus suites; aquí basta con saber cuál se montó.
vi.mock("../_components/competidores-view", () => ({ default: () => <p>Vista de competidores</p> }));
vi.mock("../_components/utes-view", () => ({ default: () => <p>Vista de UTEs</p> }));

import { toast } from "@/lib/toast";
import CompetenciaPage from "@/app/(dashboard)/competencia/page";

/** Cada vista llega con `next/dynamic`: con la suite en paralelo, el primer `import()` pasa del segundo por defecto. */
const CARGA_DE_VISTA = { timeout: 5000 };

const INDRA = {
  empresa_id: 1,
  nombre_canonico: "Indra Sistemas, S.A.",
  nif_canonico: "A28599033",
  es_ute: 0,
  es_pyme: 0,
  grupo: "Indra",
};
const SEIDOR = { ...INDRA, empresa_id: 2, nombre_canonico: "Seidor, S.A.", nif_canonico: "A58245757", grupo: null };

const LISTA = {
  items: [
    { ...INDRA, n_adjudicaciones: 148, importe_total: 412_000_000 },
    { ...SEIDOR, n_adjudicaciones: 64, importe_total: 161_000_000 },
  ],
  limit: 12,
  offset: 0,
  total: 1284,
};

const DETALLE = {
  ...INDRA,
  aliases: [
    { alias_normalizado: "indra sistemas sa", nif_variante: null, fuente: "placsp" },
    { alias_normalizado: "indra", nif_variante: null, fuente: "placsp" },
  ],
  ute_miembros: [],
  participa_en_utes: [{ empresa_id: 5, nombre_canonico: "UTE Indra-Telefónica" }],
};

const PERFIL = {
  totales: {
    contratos: 148,
    importe_total: 412_000_000,
    ofertas_medias: 3.2,
    primera_adjudicacion: "2019-03-01",
    ultima_adjudicacion: "2026-07-01",
  },
  por_cpv: [{ cpv2: "72", contratos: 62, importe: 190_000_000 }],
  por_ccaa: [{ ccaa: "Madrid", contratos: 41, importe: 128_000_000 }],
  organos_principales: [{ organo: "Agencia Tributaria", contratos: 35, importe: 107_000_000 }],
  por_anio: [{ anio: 2021, contratos: 18, importe: 42_000_000 }],
};

/** Prefijo de la ruta → respuesta; gana el primero que encaje. */
const RESPUESTAS: [string, unknown][] = [
  ["/api/v1/empresas/stats", { pct_importe: 91.8, empresas: 1284, revisiones_pendientes: 8 }],
  ["/api/v1/empresas/reviews", { items: [] }],
  ["/api/v1/empresas?", LISTA],
  ["/api/v1/competitive/empresas/", PERFIL],
  ["/api/v1/empresas/", DETALLE],
  ["/api/v1/competitive/watchlist", { items: [] }],
];
const responder = async (url: string) => RESPUESTAS.find(([prefijo]) => url.startsWith(prefijo))?.[1] ?? {};

/** URLs pedidas hasta ahora que empiezan por `prefijo`. */
const pedidas = (prefijo: string) =>
  fetchWithAuth.mock.calls.map(([url]) => url as string).filter((url) => url.startsWith(prefijo));

function pintar() {
  return render(<CompetenciaPage />, { wrapper: conProveedores() });
}

beforeEach(() => {
  estado.vista = "empresas";
  estado.admin = true;
  estado.sesionCargando = false;
  fetchWithAuth.mockReset().mockImplementation(responder);
});

describe("Competencia › qué monta cada vista", () => {
  it("en Competidores no hay línea del maestro, pero el contador de la cola sigue en su pestaña", async () => {
    estado.vista = "competidores";
    pintar();
    expect(await screen.findByText("Vista de competidores", {}, CARGA_DE_VISTA)).toBeInTheDocument();
    // Su banda del mapa llega hasta los bordes.
    expect(screen.getByTestId("espacio")).toHaveAttribute("data-bleed", "si");
    expect(screen.queryByText("Canónicas")).not.toBeInTheDocument();
    // Quien no entra en la cola también tiene que saber que hay trabajo en ella.
    await waitFor(() => expect(screen.getByTestId("contador-revision")).toHaveTextContent("8"));
    expect(pedidas("/api/v1/empresas?")).toHaveLength(0);
  });

  it("UTE no va a sangre", async () => {
    estado.vista = "utes";
    pintar();
    expect(await screen.findByText("Vista de UTEs", {}, CARGA_DE_VISTA)).toBeInTheDocument();
    expect(screen.getByTestId("espacio")).toHaveAttribute("data-bleed", "no");
  });

  it("la cola sigue reservada a administradores", async () => {
    estado.vista = "revision";
    estado.admin = false;
    pintar();
    expect(await screen.findByText("Cola reservada a administradores", {}, CARGA_DE_VISTA)).toBeInTheDocument();
    expect(pedidas("/api/v1/empresas/reviews")).toHaveLength(0);
  });

  it("mientras no se sabe quién entra, ni niega la cola ni la pide", async () => {
    estado.vista = "revision";
    estado.sesionCargando = true;
    const { container, rerender } = pintar();
    await waitFor(() => {
      expect(container.querySelector('[data-slot="empresas-esqueleto"]')).toBeNull();
      expect(container.querySelector('[data-slot="skeleton"]')).not.toBeNull();
    }, CARGA_DE_VISTA);
    expect(screen.queryByText("Cola reservada a administradores")).not.toBeInTheDocument();
    expect(pedidas("/api/v1/empresas/reviews")).toHaveLength(0);

    estado.sesionCargando = false;
    rerender(<CompetenciaPage />);
    await waitFor(() => expect(pedidas("/api/v1/empresas/reviews")).not.toHaveLength(0));
  });

  it("sin empresas lo dice una vez, y la búsqueda sin suerte también", async () => {
    fetchWithAuth.mockImplementation(async (url: string) =>
      url.startsWith("/api/v1/empresas?") ? { ...LISTA, items: [], total: 0 } : responder(url),
    );
    pintar();
    expect(await screen.findByText("El maestro todavía no tiene empresas", {}, CARGA_DE_VISTA)).toBeInTheDocument();
    expect(screen.queryByText("Ninguna empresa coincide con la búsqueda")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Buscar empresa"), { target: { value: "nadie" } });
    await waitFor(() => expect(screen.getAllByText("Ninguna empresa coincide con la búsqueda")).toHaveLength(1));
  });

  it("un administrador ve la cola y la pide", async () => {
    estado.vista = "revision";
    pintar();
    await waitFor(() => expect(pedidas("/api/v1/empresas/reviews")).not.toHaveLength(0), CARGA_DE_VISTA);
    expect(screen.queryByText("Cola reservada a administradores")).not.toBeInTheDocument();
  });
});

describe("Empresas", () => {
  it("va a sangre, con los cuatro datos de contexto, el aviso bajo umbral y sus dos salidas", async () => {
    pintar();
    expect(await screen.findByText("1.284", {}, CARGA_DE_VISTA)).toBeInTheDocument();
    expect(screen.getByTestId("espacio")).toHaveAttribute("data-bleed", "si");
    for (const etiqueta of ["Canónicas", "Importe resuelto", "Vigiladas", "Revisiones"]) {
      expect(screen.getByText(etiqueta)).toBeInTheDocument();
    }
    // Por debajo del 95 %, las cuotas de Competencia arrastran ese error.
    expect(screen.getByText("91,8%")).toBeInTheDocument();
    expect(screen.getByText("Bajo umbral")).toBeInTheDocument();
    // Un enlace y no un botón: sale de la pantalla, y así se puede abrir aparte.
    expect(screen.getByRole("link", { name: /Vigiladas/ })).toHaveAttribute("href", "/competencia?vista=competidores");

    fireEvent.click(screen.getByText("Revisiones"));
    expect(setView).toHaveBeenCalledWith("revision");
  });

  it("entra pidiendo la primera página por importe, y ordenar vuelve a pedir al servidor", async () => {
    pintar();
    const ordenar = await screen.findByRole("button", { name: "Ordenar por NIF" });
    const [primera] = pedidas("/api/v1/empresas?");
    for (const parametro of ["limit=12", "offset=0", "sort=importe", "order=desc"]) {
      expect(primera).toContain(parametro);
    }

    fireEvent.click(ordenar);

    // Ascendente: es texto, y el primer clic pide el principio del alfabeto.
    const porNif = (url: string) => url.includes("sort=nif") && url.includes("order=asc");
    await waitFor(() => expect(pedidas("/api/v1/empresas?").some(porNif)).toBe(true));
  });

  it("carga sola la ficha de la primera: identidad, una línea de actividad y el enlace al análisis", async () => {
    pintar();
    await screen.findByRole("heading", { name: "Indra Sistemas, S.A." });
    expect(screen.queryByText("Ninguna empresa coincide con la búsqueda")).not.toBeInTheDocument();

    expect(screen.getByText("Participa en UTEs")).toBeInTheDocument();
    expect(screen.getByText(/Alias vistos en fuente \(2\)/)).toBeInTheDocument();
    expect(await screen.findByText(/148 contratos/)).toBeInTheDocument();
    expect(screen.getByText(/activa mar 2019 → jul 2026/)).toBeInTheDocument();
    // El análisis tiene una sola ficha, la de Competencia: aquí no se repite con otras cifras.
    for (const pieza of ["Trayectoria por año", "Por familia CPV", "Órganos principales", "Contratos adjudicados"]) {
      expect(screen.queryByText(pieza)).not.toBeInTheDocument();
    }
    // Sin `alcance=historico`, esa ficha aplicaría el ámbito de la barra; y esta línea pide el
    // perfil sin filtros, igual que ella, así que las cifras son las mismas.
    expect(screen.getByRole("link", { name: "Abrir ficha" })).toHaveAttribute(
      "href",
      "/competencia/empresa/1?alcance=historico",
    );
    expect(pedidas("/api/v1/competitive/empresas/")).toContain("/api/v1/competitive/empresas/1/perfil");
  });

  it("si el perfil falla, la ficha lo dice y sigue ofreciendo la de Competencia", async () => {
    fetchWithAuth.mockImplementation((url: string) =>
      url.startsWith("/api/v1/competitive/empresas/") ? Promise.reject(new Error("500")) : responder(url),
    );
    pintar();

    expect(await screen.findByText("No se pudo cargar la actividad.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir ficha" })).toBeInTheDocument();
  });

  it("«Vigilar» de la ficha es el control único y avisa de la alerta diaria", async () => {
    pintar();
    // Nombre exacto: el de la ficha; los de las filas dicen «Vigilar empresa».
    const vigilar = await screen.findByRole("button", { name: "Vigilar" });
    expect(vigilar).toHaveAttribute("data-slot", "seguir-boton");
    // Deshabilitado hasta saber qué se vigila: a ciegas podría pedir un alta repetida.
    await waitFor(() => expect(vigilar).toBeEnabled());

    fireEvent.click(vigilar);

    expect(toast).toHaveBeenCalledWith("Añadida a la vigilancia · alerta diaria");
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/competitive/watchlist", {
        empresa_id: 1,
        frequency: "daily",
      }),
    );
  });

  it("el grupo de la ficha filtra el maestro", async () => {
    pintar();
    await screen.findByRole("heading", { name: "Indra Sistemas, S.A." });

    fireEvent.click(screen.getByRole("button", { name: "Grupo Indra" }));
    const buscador = screen.getByLabelText("Buscar empresa");
    expect(buscador).toHaveValue("Indra");
    // Sin esta marca, «/» no encuentra el buscador y abre la paleta.
    expect(buscador).toHaveAttribute("data-search-input");
  });
});
