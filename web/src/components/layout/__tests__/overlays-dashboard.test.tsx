/**
 * Overlays del dashboard bajo demanda (`overlays-dashboard.tsx`): al entrar no
 * se descarga ninguno, y cada disparador los abre a la primera.
 *
 * Cada overlay es un doble cuya factoría anota que se descargó. Va con
 * `vi.resetModules` más `vi.doMock` en cada test: `resetModules` no reinicia el
 * registro de mocks, y con `vi.mock` la factoría correría una vez por fichero.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";

const { descargados, ociosas } = vi.hoisted(() => ({
  descargados: new Set<string>(),
  ociosas: [] as Array<() => void>,
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

function doblarOverlays() {
  vi.doMock("@/components/command-palette", () => {
    descargados.add("paleta");
    return { CommandPalette: () => <p>paleta de comandos</p> };
  });
  vi.doMock("@/components/keyboard-help", async () => {
    descargados.add("ayuda");
    const { useUiStore } = await import("@/lib/ui-store");
    return { KeyboardHelp: () => <p>ayuda {useUiStore((s) => s.shortcutsHelpOpen) ? "abierta" : "cerrada"}</p> };
  });
  vi.doMock("@/components/asistente/asistente-panel", async () => {
    descargados.add("asistente");
    const { useAsistente } = await import("@/lib/asistente-store");
    return { AsistentePanel: () => <p>asistente {useAsistente((s) => s.abierto) ? "abierto" : "cerrado"}</p> };
  });
  vi.doMock("@/components/pliego/comparacion-bandeja", () => {
    descargados.add("bandeja");
    return { BandejaComparacion: () => <p>bandeja de comparación</p> };
  });
  vi.doMock("@/components/ficha/ficha-flotante", () => {
    descargados.add("ficha");
    return { FichaFlotante: () => <p>ficha flotante</p> };
  });
  vi.doMock("@/components/correo-telemetry", () => {
    descargados.add("correo");
    return { CorreoTelemetry: () => <p>contador del correo</p> };
  });
}

/** Monta el dashboard con los atajos de verdad y módulos recién importados. */
async function montar(searchParams = "") {
  vi.resetModules();
  doblarOverlays();
  descargados.clear();
  const { OverlaysDashboard, FichaFlotanteDiferida } = await import("@/components/layout/overlays-dashboard");
  const { useKeyboardShortcuts } = await import("@/hooks/use-keyboard-shortcuts");
  const { useUiStore } = await import("@/lib/ui-store");
  const { useBandejaComparacion } = await import("@/hooks/use-comparacion");
  const { useAsistente } = await import("@/lib/asistente-store");

  // La ficha cuelga de la ranura `lateral` del marco, no de `OverlaysDashboard`.
  function Dashboard() {
    useKeyboardShortcuts();
    return (
      <>
        <OverlaysDashboard />
        <FichaFlotanteDiferida />
      </>
    );
  }
  render(<Dashboard />, { wrapper: withNuqsTestingAdapter({ searchParams }) });
  return { useUiStore, useBandejaComparacion, useAsistente };
}

const DESCARGA = { timeout: 15_000 };

/** El overlay llega descargado y pintado. */
async function esperarOverlay(clave: string, texto: string) {
  expect(await screen.findByText(texto, {}, DESCARGA)).toBeInTheDocument();
  expect(descargados.has(clave)).toBe(true);
}

beforeEach(() => {
  ociosas.length = 0;
  // La precarga de la paleta espera a que el navegador esté ocioso: aquí lo decide el test.
  vi.stubGlobal("requestIdleCallback", (cb: () => void) => ociosas.push(cb));
  vi.stubGlobal("cancelIdleCallback", () => {});
});

// El primer import de módulos nuevos pasa de los 5 s en una máquina cargada.
describe("OverlaysDashboard", { timeout: 30_000 }, () => {
  it("al entrar no descarga ni pinta ninguno de los cinco", async () => {
    await montar();

    expect([...descargados]).toEqual([]);
    expect(screen.queryByText(/paleta|ayuda|asistente|bandeja|ficha/)).toBeNull();
  });

  it("⌘K abre la paleta a la primera, con un marco mínimo mientras llega, y otra vez la cierra", async () => {
    const { useUiStore } = await montar();

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.getByRole("dialog", { name: "Paleta de comandos" })).toHaveAttribute("aria-busy", "true");
    await esperarOverlay("paleta", "paleta de comandos");

    fireEvent.keyDown(window, { key: "k", metaKey: true });
    expect(useUiStore.getState().commandOpen).toBe(false);
    expect(screen.queryByText("paleta de comandos")).toBeNull();
  });

  it("el fondo del marco de carga cierra la paleta, como el de la paleta", async () => {
    const { useUiStore } = await montar();

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Cerrar paleta de comandos" }));

    expect(useUiStore.getState().commandOpen).toBe(false);
    expect(screen.queryByRole("dialog", { name: "Paleta de comandos" })).toBeNull();
    // Que la descarga en vuelo acabe aquí y no anote nada en el test siguiente.
    await vi.dynamicImportSettled();
  });

  it("con el navegador ocioso adelanta la descarga de la paleta sin abrirla", async () => {
    await montar();
    expect(ociosas).toHaveLength(1);
    expect(descargados.has("paleta")).toBe(false);

    act(() => ociosas[0]());

    await vi.waitFor(() => expect(descargados.has("paleta")).toBe(true), DESCARGA);
    expect(screen.queryByText("paleta de comandos")).toBeNull();
  });

  it("«?» abre la ayuda, que sigue montada al cerrarse para animar la salida", async () => {
    await montar();

    fireEvent.keyDown(window, { key: "?" });
    await esperarOverlay("ayuda", "ayuda abierta");

    fireEvent.keyDown(window, { key: "?" });
    expect(screen.getByText("ayuda cerrada")).toBeInTheDocument();
  });

  it("el asistente se descarga al abrirse y no se desmonta al cerrarlo (conserva la conversación)", async () => {
    const { useAsistente } = await montar();

    act(() => useAsistente.getState().abrir({ pregunta: "¿Qué vence esta semana?" }));
    await esperarOverlay("asistente", "asistente abierto");

    act(() => useAsistente.getState().setAbierto(false));
    expect(screen.getByText("asistente cerrado")).toBeInTheDocument();
  });

  it("la bandeja aparece con su primer expediente y se va al vaciarla", async () => {
    const { useBandejaComparacion } = await montar();

    act(() => {
      useBandejaComparacion.getState().alternar({ id: "EXP-1", titulo: "Mantenimiento SAP" });
    });
    await esperarOverlay("bandeja", "bandeja de comparación");

    act(() => useBandejaComparacion.getState().vaciar());
    expect(screen.queryByText("bandeja de comparación")).toBeNull();
  });

  it("la ficha flotante se descarga cuando la URL trae `?ver=`", async () => {
    await montar("?ver=EXP-1");
    await esperarOverlay("ficha", "ficha flotante");
  });

  it("el contador del correo se descarga cuando se llega desde un enlace marcado", async () => {
    await montar("?correo=resumen.2026123007-daily.radar");
    await esperarOverlay("correo", "contador del correo");
  });
});
