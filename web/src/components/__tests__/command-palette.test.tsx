import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { useUiStore } from "@/lib/ui-store";
import { conProveedores } from "@/test/proveedores";

const { apiGet, registrarEvento, acceso, push, setTheme, writeText, filtros } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  registrarEvento: vi.fn(),
  // Administrador de la plataforma y rol en la organización activa (la 7):
  // juntos deciden qué espacios ofrece la paleta.
  acceso: { admin: true, rol: "member" },
  push: vi.fn(),
  setTheme: vi.fn(),
  writeText: vi.fn(),
  filtros: { activos: {} as Record<string, string>, ruta: "/mercado" },
}));
vi.mock("@/lib/api-client", () => ({ apiGet }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));
vi.mock("@/hooks/use-organization", () => ({
  // Réplica de la real: `undefined` es «todavía no se sabe»; `null`, «no hay ninguna».
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 7,
  useOrganizations: () => ({
    isLoading: false,
    data: [{ id: 7, name: "Acme", role: acceso.rol, is_personal: false }],
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => filtros.ruta }));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "light", setTheme }) }));
vi.mock("@/hooks/use-admin", () => ({ useAdmin: () => acceso.admin }));
vi.mock("@/lib/filters", () => ({ useWithFilters: () => (p: string) => p, useFilterParams: () => filtros.activos }));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { CommandPalette } from "@/components/command-palette";
import { toast } from "@/lib/toast";
import { formatCompactCurrency } from "@/lib/utils";

beforeEach(() => {
  vi.resetAllMocks();
  useUiStore.setState({ commandOpen: false, savedViewsOpen: false });
  Object.assign(filtros, { activos: {}, ruta: "/mercado" });
  Object.assign(acceso, { admin: true, rol: "member" });
  Object.assign(navigator, { clipboard: { writeText } });
});

const pintar = (extra?: React.ReactNode) =>
  render(
    <>
      {extra}
      <CommandPalette />
    </>,
    { wrapper: conProveedores() },
  );

/** La paleta abierta, con estos filtros activos en la pantalla. */
function abrir(activos: Record<string, string> = {}) {
  filtros.activos = activos;
  useUiStore.setState({ commandOpen: true });
  pintar();
}

const buscador = () => screen.getByPlaceholderText("Licitación, órgano, empresa, NIF o página…");
const teclear = (value: string) => fireEvent.change(buscador(), { target: { value } });
const pulsar = (texto: string | RegExp) => fireEvent.click(screen.getByText(texto));
const abierta = () => useUiStore.getState().commandOpen;

describe("CommandPalette", () => {
  it("cerrada no pinta nada", () => {
    const { container } = pintar();
    expect(container).toBeEmptyDOMElement();
  });

  it("es una capa modal opaca, con acciones y con la lupa del buscador, sin destellos", () => {
    abrir();
    const dialogo = screen.getByRole("dialog", { name: "Paleta de comandos" });
    expect(screen.getByText("Abrir asistente")).toBeInTheDocument();
    // El campo de ⌘K es un buscador: Search, no Sparkles (que decía «IA»).
    expect(dialogo.querySelector(".lucide-sparkles")).toBeNull();
    expect(dialogo.querySelector(".lucide-search")).not.toBeNull();
    expect(dialogo.innerHTML).not.toMatch(/tf-glass|shadow-2xl|backdrop-blur/);
    expect(dialogo.querySelector(".bg-popover")).toHaveClass("shadow-lg");
    // Sin filtros no hay nada que hacer con ellos.
    expect(screen.queryByText("Acciones con filtros")).not.toBeInTheDocument();
  });

  it("cierra con Escape a nivel de documento y restaura el foco al disparador", () => {
    pintar(
      <button type="button" onClick={() => useUiStore.setState({ commandOpen: true })}>
        Abrir paleta
      </button>,
    );
    const disparador = screen.getByRole("button", { name: "Abrir paleta" });
    disparador.focus();
    fireEvent.click(disparador);
    expect(buscador()).toHaveFocus();

    // El botón del velo queda fuera de `<Command>`.
    screen.getByRole("button", { name: "Cerrar paleta de comandos" }).focus();
    fireEvent.keyDown(document, { key: "Escape" });

    expect(abierta()).toBe(false);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(disparador).toHaveFocus();
  });

  it("atrapa Tab y Shift+Tab dentro del diálogo mientras está abierto", () => {
    abrir();
    expect(buscador()).toHaveFocus();

    // Desde el último elemento enfocable, Tab vuelve al primero; desde ahí, Shift+Tab al último.
    fireEvent.keyDown(document, { key: "Tab" });
    expect(screen.getByRole("button", { name: "Cerrar paleta de comandos" })).toHaveFocus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(buscador()).toHaveFocus();
  });

  it("encuentra un espacio por sus términos de oficio aunque la descripción no los nombre", () => {
    abrir();
    teclear("scoring");
    expect(screen.getByText("Mi perfil")).toBeInTheDocument();
  });

  // Mismo criterio que el rail: la paleta es la otra puerta a los espacios.
  it.each([
    ["owner", true],
    ["member", false],
  ])("a un rol «%s» sin ser administrador, ¿le ofrece Dirección? %s; Administración, nunca", (rol, conDireccion) => {
    Object.assign(acceso, { admin: false, rol });
    abrir();
    // El espacio y, como pista, cada una de sus vistas.
    expect(screen.queryAllByText("Dirección").length > 0).toBe(conDireccion);
    expect(screen.queryByText("Administración")).not.toBeInTheDocument();
  });

  it("elegir una pantalla navega y cierra", () => {
    abrir();
    pulsar("Resumen");
    expect(push).toHaveBeenCalledWith("/resumen");
    expect(abierta()).toBe(false);
  });

  it("cambia el tema", () => {
    abrir();
    pulsar(/Cambiar tema/);
    expect(setTheme).toHaveBeenCalledWith("dark");
  });

  it("ofrece saltar a la licitación si lo escrito parece un expediente", () => {
    abrir();
    teclear("ES-2024-12345");
    expect(screen.getByText("Saltar a")).toBeInTheDocument();
    pulsar(/Ir a licitación/);
    expect(push).toHaveBeenCalledWith("/detalle?lic=ES-2024-12345");
  });
});

describe("CommandPalette — Acciones con filtros", () => {
  it("«Guardar vista actual» abre las vistas guardadas y cierra la paleta", () => {
    abrir({ q: "obras" });
    expect(screen.getByText("Acciones con filtros")).toBeInTheDocument();
    pulsar("Guardar vista actual");
    expect(useUiStore.getState().savedViewsOpen).toBe(true);
    expect(abierta()).toBe(false);
  });

  it("«Crear regla de watchlist» lleva los filtros a la pantalla de reglas", () => {
    const activos = { q: "obras", estado: "PUB" };
    abrir(activos);
    pulsar("Crear regla de watchlist con estos filtros");
    expect(push).toHaveBeenCalledWith(`/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(activos))}`);
  });

  // Excel se pide como `excel`: con `xlsx` la API responde 422.
  it.each([
    ["CSV", "csv"],
    ["Excel", "excel"],
  ])("«Exportar %s» pide format=%s con los filtros activos y descarga el fichero", async (nombre, formato) => {
    // jsdom no implementa ni la respuesta ni el object URL de la descarga.
    const fetchMock = vi.fn(async (_url: string) => new Response("id;titulo", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = vi.fn(() => "blob:stub");
    URL.revokeObjectURL = vi.fn();
    const clic = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    abrir({ q: "obras" });
    pulsar(`Exportar ${nombre} (vista actual)`);

    await waitFor(() => expect(clic).toHaveBeenCalledTimes(1));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const { searchParams } = new URL(fetchMock.mock.calls[0][0], "http://localhost");
    expect(searchParams.get("format")).toBe(formato);
    expect(searchParams.get("q")).toBe("obras");
  });

  it("en Licitaciones no ofrece exportar: bajaría otras que las que se ven", () => {
    filtros.ruta = "/detalle";
    abrir({ ccaa: "Madrid" });
    expect(screen.getByText("Guardar vista actual")).toBeInTheDocument();
    expect(screen.queryByText(/^Exportar/)).not.toBeInTheDocument();
  });

  it("«Copiar enlace con filtros» copia la URL y lo dice", async () => {
    writeText.mockResolvedValueOnce(undefined);
    abrir({ q: "obras" });
    pulsar("Copiar enlace con filtros");
    expect(writeText).toHaveBeenCalledWith(window.location.href);
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Enlace copiado"));
  });

  it("si el portapapeles rechaza la copia, no dice «Enlace copiado»", async () => {
    writeText.mockRejectedValueOnce(new Error("NotAllowedError"));
    abrir({ q: "obras" });
    pulsar("Copiar enlace con filtros");
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("No se pudo copiar el enlace"));
    expect(toast.success).not.toHaveBeenCalled();
  });
});

describe("CommandPalette — búsqueda global", () => {
  const INDRA = { tipo: "empresa", id: "42", titulo: "Indra Soluciones", subtitulo: "A28599033", exacto: false };
  const MADRID = { tipo: "organo", id: "ayto", titulo: "Ayuntamiento de Madrid", subtitulo: "12", exacto: false };

  function buscar(q: string, resultados: object[], tipos = ["expediente", "empresa", "organo", "oportunidad"]) {
    apiGet.mockResolvedValue({ q, resultados, tipos_buscados: tipos });
    abrir();
    teclear(q);
  }

  it("pide /search/global con la organización activa, agrupa por tipo y abre lo elegido", async () => {
    buscar("indra", [
      INDRA,
      MADRID,
      { tipo: "oportunidad", id: "9", titulo: "Soporte SAP Indra", subtitulo: "qualifying", exacto: false },
    ]);

    expect(await screen.findByText("Indra Soluciones")).toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledWith(
      "/api/v1/search/global",
      expect.objectContaining({ params: { query: { q: "indra", limit: 5, organization_id: 7 } } }),
    );
    // Por su encabezado: «Órganos» es también una página del menú.
    for (const grupo of ["Empresas", "Órganos", "Oportunidades de tu equipo"]) {
      expect(screen.getByText(grupo, { selector: "[cmdk-group-heading]" })).toBeInTheDocument();
    }
    expect(screen.getByText("12 expedientes")).toBeInTheDocument();

    pulsar("Indra Soluciones");
    expect(push).toHaveBeenCalledWith("/competencia/empresa/42");
    expect(registrarEvento).toHaveBeenCalledWith("busqueda_realizada", {
      superficie: "paleta",
      con_resultados: "si",
      tipo_resultado: "empresa",
    });
    expect(abierta()).toBe(false);
  });

  it("un órgano abre su ficha", async () => {
    buscar("madrid", [MADRID]);

    fireEvent.click(await screen.findByText(MADRID.titulo));
    expect(push).toHaveBeenCalledWith(`/organos/ficha?organo=${encodeURIComponent(MADRID.titulo)}`);
  });

  describe("expedientes", () => {
    const SAP = {
      tipo: "expediente",
      id: "EXP/2026 1",
      titulo: "El objeto del contrato es la contratación del mantenimiento de SAP",
      subtitulo: "Ayuntamiento de Bilbao",
      exacto: false,
    };
    const fila = async () => (await screen.findByText("mantenimiento de SAP")).closest("[cmdk-item]")!;

    beforeEach(() => {
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date("2026-12-01T10:00:00+01:00"));
      window.history.replaceState(null, "", "/radar?tecnologia=SAP");
    });
    afterEach(() => window.history.replaceState(null, "", "/"));

    // Dos expedientes de título parecido se distinguen por de quién son, cuánto y hasta cuándo.
    it.each([
      ["abierto", { estado: "PUB", fecha_limite: "2026-12-16", importe: 120000 }, "cierra en 15 días"],
      ["fuera de plazo", { estado: "EV", fecha_limite: "2026-11-28", importe: 120000 }, "venció hace 3 días"],
      // Manda el estado: una fecha límite futura en algo adjudicado no invita a nada.
      ["adjudicado", { estado: "ADJ", fecha_limite: "2026-12-16", importe: 120000 }, "Adjudicada"],
    ])("%s: órgano, importe y situación", async (_caso, datos, situacion) => {
      buscar("sap", [{ ...SAP, ...datos }]);
      const texto = (await fila()).textContent;
      expect(texto).toContain("Ayuntamiento de Bilbao");
      expect(texto).toContain(formatCompactCurrency(120000));
      expect(texto).toContain(situacion);
    });

    it("con una API que aún no manda esos campos enseña el órgano y no inventa nada", async () => {
      buscar("sap", [SAP]);
      expect((await fila()).textContent).toMatch(/Ayuntamiento de Bilbao, Expediente$/);
    });

    it("elegirlo abre su ficha sin salir de la pantalla", async () => {
      buscar("sap", [SAP]);
      fireEvent.click(await fila());
      expect(push).not.toHaveBeenCalled();
      expect(window.location.pathname).toBe("/radar");
      const params = new URLSearchParams(window.location.search);
      expect(params.get("ver")).toBe(SAP.id);
      expect(params.get("tecnologia")).toBe("SAP");
      expect(abierta()).toBe(false);
    });
  });

  it("un NIF exacto abre el perfil sin pasar por la lista", async () => {
    buscar("A28599033", [{ ...INDRA, exacto: true }]);

    await waitFor(() => expect(push).toHaveBeenCalledWith("/competencia/empresa/42"));
    expect(abierta()).toBe(false);
  });

  it("sin coincidencias dice qué buscó y ofrece buscar en licitaciones", async () => {
    buscar("zzzz", [], ["expediente", "empresa", "organo"]);

    const aviso = await screen.findByText(/Sin coincidencias para «zzzz»/);
    expect(aviso).toHaveTextContent("en expedientes, empresas y órganos.");
    // Sin `oportunidad` en lo buscado, la paleta no deja creer que el equipo no tiene ninguna.
    expect(aviso).toHaveTextContent("Sin organización activa no se buscan oportunidades.");

    pulsar(/en licitaciones/);
    expect(push).toHaveBeenCalledWith("/detalle?q=zzzz&plazo=todas");
    expect(registrarEvento).toHaveBeenCalledWith("busqueda_realizada", { superficie: "paleta", con_resultados: "no" });
  });

  it("no consulta con menos de tres caracteres", () => {
    abrir();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    teclear("in");
    act(() => vi.advanceTimersByTime(350));
    expect(apiGet).not.toHaveBeenCalled();
  });
});
