import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { SimulacionPrecio } from "@/hooks/use-simulador-precio";
import type { ChatTurn } from "@/hooks/use-ask";
import { useUiStore } from "@/lib/ui-store";

interface SimuladorQueryMock {
  data: SimulacionPrecio | undefined;
  isLoading: boolean;
  isPending: boolean;
  isError: boolean;
  isPlaceholderData: boolean;
  error: Error | null;
  refetch: ReturnType<typeof vi.fn>;
}

const {
  toastMock,
  simuladorRefetch,
  propioState,
  todasLasAdjudicacionesMock,
  routerPush,
} = vi.hoisted(() => ({
  toastMock: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
    warning: vi.fn(),
  },
  simuladorRefetch: vi.fn(),
  propioState: {
    current: {
      data: undefined as SimulacionPrecio | undefined,
      isLoading: false,
      isPending: false,
      isError: false,
      isPlaceholderData: false,
      error: null as Error | null,
    },
  },
  todasLasAdjudicacionesMock: vi.fn(),
  routerPush: vi.fn(),
}));

const REFERENCIA_SIMULADOR: SimulacionPrecio = {
  licitacion_id: "LIC-1",
  formula_tipo: "proporcional_inversa",
  puntos_precio: 45,
  puntos_precio_origen: "pliego",
  temeridad_sobre_media: false,
  escenarios: [
    { baja: 0.05, puntos: 9, temeraria: false },
    { baja: 0.25, puntos: 45, temeraria: true },
  ],
  hueco_vs_referencia: null,
  baja_referencia: null,
  sin_calculo: null,
};

vi.mock("@/lib/toast", () => ({ toast: toastMock }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: routerPush }) }));
vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: "light", setTheme: vi.fn() }) }));
vi.mock("@/hooks/use-acceso-espacios", () => ({
  useAccesoEspacios: () => ({ isAdmin: false, gestionaOrganizacion: false }),
}));
vi.mock("@/lib/filters", () => ({
  useWithFilters: () => (path: string) => path,
  useFilterParams: () => ({}),
}));
vi.mock("@/hooks/use-busqueda-global", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-busqueda-global")>()),
  useBusquedaGlobal: () => ({ data: undefined, pendiente: false, isError: false, q: "" }),
}));
vi.mock("@/hooks/use-prediccion-baja", () => ({
  usePrediccionBaja: () => ({ data: undefined }),
}));
vi.mock("@/hooks/use-tender-fact-sheet", () => ({
  useTenderFactSheet: () => ({ data: undefined }),
}));
vi.mock("@/hooks/use-competencia-esperada", () => ({
  useCompetenciaEsperada: () => ({ data: undefined }),
}));
vi.mock("@/hooks/use-simulador-precio", () => ({
  useSimuladorPrecio: (
    licitacionId: string | null,
    bajas: readonly number[] = [],
  ): SimuladorQueryMock => {
    if (!licitacionId) {
      return {
        data: undefined,
        isLoading: false,
        isPending: false,
        isError: false,
        isPlaceholderData: false,
        error: null,
        refetch: simuladorRefetch,
      };
    }
    if (bajas.length === 0) {
      return {
        data: REFERENCIA_SIMULADOR,
        isLoading: false,
        isPending: false,
        isError: false,
        isPlaceholderData: false,
        error: null,
        refetch: simuladorRefetch,
      };
    }
    return {
      ...propioState.current,
      refetch: simuladorRefetch,
    };
  },
}));
vi.mock("@/hooks/use-empresa-competencia", () => ({
  useAdjudicacionesEmpresa: () => ({
    data: {
      total: 1,
      limit: 25,
      offset: 0,
      items: [
        {
          licitacion_id: "EXP-100",
          titulo: "Servicios SAP",
          fecha_adjudicacion: "2026-06-01",
          organo_contratacion: "Ministerio de Hacienda",
          ccaa: "Madrid",
          cpv: "72000000",
          presupuesto_comparable: 100_000,
          presupuesto_licitacion: 100_000,
          importe_adjudicado: 85_000,
          baja_pct: 15,
          n_ofertas_recibidas: 4,
        },
      ],
    },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  todasLasAdjudicaciones: (...args: unknown[]) => todasLasAdjudicacionesMock(...args),
}));
vi.mock("react-markdown", () => ({
  default: ({ children }: { children: string }) => <p>{children}</p>,
}));

import { MOTIVOS_SIN_CALCULO, SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { CompanyAwards } from "@/components/competitors/company-awards";
import { CommandPalette } from "@/components/command-palette";
import { ChatThread } from "@/components/chat-thread";

function renderWithProviders(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <TooltipProvider>{children}</TooltipProvider>
      </QueryClientProvider>
    ),
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  useUiStore.setState({ commandOpen: false, savedViewsOpen: false });
  propioState.current = {
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    isPlaceholderData: false,
    error: null,
  };
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useUiStore.setState({ commandOpen: false, savedViewsOpen: false });
});

describe("SimuladorPuntuacion — estados de `propio`", () => {
  function enviarBaja(valor = "12") {
    fireEvent.change(screen.getByLabelText("Tu baja (%)"), { target: { value: valor } });
    fireEvent.click(screen.getByRole("button", { name: "Simular" }));
  }

  it("muestra error en línea y reintenta con `propio.refetch()` cuando `propio.isError` es true", () => {
    propioState.current = {
      data: undefined,
      isLoading: false,
      isPending: false,
      isError: true,
      isPlaceholderData: false,
      error: new Error("Tiempo de espera agotado"),
    };

    renderWithProviders(<SimuladorPuntuacion licitacionId="LIC-1" />);
    enviarBaja("14");

    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveTextContent("No se pudo simular tu baja");
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    expect(simuladorRefetch).toHaveBeenCalledTimes(1);
  });

  it("avisa y atenúa el resultado previo cuando `propio.isPlaceholderData` es true", () => {
    propioState.current = {
      data: {
        ...REFERENCIA_SIMULADOR,
        escenarios: [{ baja: 0.1, puntos: 30, temeraria: false }],
      },
      isLoading: false,
      isPending: false,
      isError: false,
      isPlaceholderData: true,
      error: null,
    };

    renderWithProviders(<SimuladorPuntuacion licitacionId="LIC-1" />);
    enviarBaja("18");

    const aviso = screen.getByRole("status");
    expect(aviso).toHaveTextContent(/Calculando…/);
    expect(aviso.closest("[aria-busy='true']")).toBeNull();
    const resultado = screen.getByText(/Con una baja del 10,0% obtienes/);
    expect(resultado.closest("p")).toHaveClass("opacity-50");
    expect(resultado.closest("[aria-busy='true']")).not.toBeNull();
  });

  it("muestra estado de carga cuando `propio.isPending` es true", () => {
    propioState.current = {
      data: undefined,
      isLoading: true,
      isPending: true,
      isError: false,
      isPlaceholderData: false,
      error: null,
    };

    renderWithProviders(<SimuladorPuntuacion licitacionId="LIC-1" />);
    enviarBaja("12");

    expect(screen.getByRole("status")).toHaveTextContent("Calculando…");
  });

  it("renderiza el motivo de `sin_calculo` cuando `propio.data.sin_calculo` llega relleno", () => {
    propioState.current = {
      data: {
        ...REFERENCIA_SIMULADOR,
        escenarios: [],
        sin_calculo: "formula_no_calculable",
      },
      isLoading: false,
      isPending: false,
      isError: false,
      isPlaceholderData: false,
      error: null,
    };

    renderWithProviders(<SimuladorPuntuacion licitacionId="LIC-1" />);
    enviarBaja("15");

    expect(screen.getByText("Sin puntos que simular")).toBeInTheDocument();
    expect(screen.getByText(MOTIVOS_SIN_CALCULO.formula_no_calculable)).toBeInTheDocument();
  });
});

describe("CompanyAwards — manejo de error en `exportAwards`", () => {
  it("captura fallos en la exportación sin rechazo no controlado y avisa con `toast.error`", async () => {
    const rechazosNoControlados: unknown[] = [];
    const onRejection = (reason: unknown) => {
      rechazosNoControlados.push(reason);
    };
    process.on("unhandledRejection", onRejection);

    todasLasAdjudicacionesMock.mockRejectedValueOnce(new Error("Fallo de red al exportar"));

    try {
      renderWithProviders(<CompanyAwards empresaId={42} scopeQuery="" />);
      const boton = screen.getByRole("button", { name: /Exportar CSV/ });
      fireEvent.click(boton);

      await waitFor(() =>
        expect(toastMock.error).toHaveBeenCalledWith("No se pudo exportar el CSV", {
          description: "Fallo de red al exportar",
        }),
      );
      await waitFor(() => expect(boton).toBeEnabled());
      expect(rechazosNoControlados).toHaveLength(0);
    } finally {
      process.off("unhandledRejection", onRejection);
    }
  });
});

describe("CommandPalette — cierre global con Escape y foco accesible", () => {
  function DemoConDisparador() {
    const setOpen = useUiStore((s) => s.setCommandOpen);
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Abrir paleta
        </button>
        <CommandPalette />
      </>
    );
  }

  it("cierra con Escape a nivel de documento y restaura el foco al disparador", () => {
    renderWithProviders(<DemoConDisparador />);
    const disparador = screen.getByRole("button", { name: "Abrir paleta" });
    disparador.focus();
    expect(document.activeElement).toBe(disparador);

    fireEvent.click(disparador);
    const buscador = screen.getByPlaceholderText(/Buscar páginas/);
    expect(document.activeElement).toBe(buscador);

    // Mueve el foco al botón del velo (fuera de <Command>) y pulsa Escape en document.
    const cerrarVelo = screen.getByRole("button", { name: "Cerrar paleta de comandos" });
    cerrarVelo.focus();
    fireEvent.keyDown(document, { key: "Escape" });

    expect(useUiStore.getState().commandOpen).toBe(false);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(disparador);
  });

  it("atrapa Tab y Shift+Tab dentro del diálogo mientras está abierto", () => {
    useUiStore.setState({ commandOpen: true });
    renderWithProviders(<CommandPalette />);

    const cerrarVelo = screen.getByRole("button", { name: "Cerrar paleta de comandos" });
    const buscador = screen.getByPlaceholderText(/Buscar páginas/);
    expect(document.activeElement).toBe(buscador);

    // Desde el último elemento enfocable, Tab vuelve al primero.
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(cerrarVelo);

    // Desde el primero, Shift+Tab vuelve al último.
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(buscador);
  });
});

describe("ChatThread — respeta el scroll manual durante el streaming", () => {
  it("no arrastra hacia abajo si el usuario subió más de 120 px, pero sí al enviar un turno nuevo", () => {
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
      frames.push(cb);
      return frames.length;
    });
    vi.stubGlobal("cancelAnimationFrame", () => {});
    const scrollSpy = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(() => {});

    const turnoUsuario: ChatTurn = { role: "user", content: "Primera pregunta" };
    const { container, rerender } = renderWithProviders(
      <div data-testid="scroll-box">
        <ChatThread
          messages={[turnoUsuario, { role: "assistant", content: "Inicio" }]}
          streaming
          loading
          error={null}
        />
      </div>,
    );

    const scrollBox = container.querySelector("[data-testid='scroll-box']") as HTMLDivElement;
    scrollBox.style.overflowY = "auto";
    Object.defineProperty(scrollBox, "scrollHeight", { value: 1000, configurable: true });
    Object.defineProperty(scrollBox, "clientHeight", { value: 400, configurable: true });
    Object.defineProperty(scrollBox, "scrollTop", { value: 100, writable: true, configurable: true });

    // Vacía cualquier frame del montaje inicial.
    frames.length = 0;
    scrollSpy.mockClear();

    // Llega un nuevo fragmento de streaming mientras el usuario está a 500 px del final.
    rerender(
      <div data-testid="scroll-box">
        <ChatThread
          messages={[turnoUsuario, { role: "assistant", content: "Inicio y continuación" }]}
          streaming
          loading
          error={null}
        />
      </div>,
    );
    for (const cb of frames.splice(0)) cb(performance.now());
    expect(scrollSpy).not.toHaveBeenCalled();

    // El usuario envía un nuevo mensaje: aunque esté arriba, vuelve al final.
    rerender(
      <div data-testid="scroll-box">
        <ChatThread
          messages={[
            turnoUsuario,
            { role: "assistant", content: "Inicio y continuación" },
            { role: "user", content: "Segunda pregunta" },
            { role: "assistant", content: "" },
          ]}
          streaming
          loading
          error={null}
        />
      </div>,
    );
    for (const cb of frames.splice(0)) cb(performance.now());
    expect(scrollSpy).toHaveBeenCalledTimes(1);
  });
});
