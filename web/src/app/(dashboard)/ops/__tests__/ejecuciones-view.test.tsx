/** Ops › Ejecuciones: qué pasó con cada paso del cierre, tal como lo dice su fila en la API. */
import { describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import { formatDateTime } from "@/lib/utils";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
// Trae su propia consulta y su propio test.
vi.mock("../_components/ejecuciones/pliegos-card", () => ({ PliegosCard: () => null }));

import EjecucionesView from "../_components/ejecuciones-view";
import { colgada, fallo, montarOps, pedidas } from "./montar-ops";

const paso = (nombre: string, ultimo_estado: string, cambios: object = {}) => ({
  paso: nombre,
  tier: "bloqueante",
  ultimo_estado,
  ultima_ejecucion: "2026-10-08T21:55:00+00:00",
  ultima_ok: "2026-10-08T21:55:00+00:00",
  ultimo_fallo: null,
  ultimo_error: null,
  fallos: 0,
  ejecuciones: 23,
  ...cambios,
});

const ROTO = paso("ml_scoring", "error", {
  ultima_ejecucion: "2026-10-08T21:44:00+00:00",
  ultima_ok: "2026-10-02T21:44:00+00:00",
  ultimo_fallo: "2026-10-08T21:44:00+00:00",
  ultimo_error: "ModelArtifactMismatch: el artefacto no coincide",
  fallos: 7,
});
const SIN_FALLO = [
  paso("kpi_precompute", "ok"),
  paso("retention_cleanup", "omitido", { ultima_ok: "2026-10-08T06:29:00+00:00", ejecuciones: 6 }),
  paso("drift_checks", "sin_ejecuciones", {
    tier: "advisory",
    ultima_ejecucion: null,
    ultima_ok: null,
    ejecuciones: 0,
  }),
];

const resumen = (pasos_en_error: number, pasos: object[]) => ({
  ventana_dias: 7,
  horizonte_dias: 90,
  pasos_en_error,
  generado_at: "2026-10-09T02:00:00+00:00",
  pasos,
  trabajos: [
    {
      tipo: "ficha_pliego",
      pendientes: 2,
      en_curso: 1,
      fallidos: 11,
      hechos: 40,
      ultimo_fallo: "2026-10-05T15:40:00+00:00",
      ultimo_error: "RuntimeError: La licitación no referencia ningún pliego descargable",
    },
  ],
});

const montar = (ejecuciones: unknown = resumen(1, [ROTO, ...SIN_FALLO]), admin = true) =>
  montarOps(
    <EjecucionesView />,
    (url) => {
      if (url.startsWith("/api/v1/admin/ejecuciones")) return ejecuciones;
      // Las tareas, los pliegos y la IA tienen su propio test: aquí, sin llegar.
      if (/\/admin\/(tareas|pliegos|ia)/.test(url)) return colgada();
      if (!url.startsWith("/api/v1/admin/dlq")) return {};
      return { estado: "abiertas", items: [], resumen: [], resumen_errores: [] };
    },
    admin,
  );

const filaDe = async (texto: string) => (await screen.findByText(texto)).closest("tr")!;

describe("Ops › Ejecuciones", () => {
  it("resume arriba cuántos pasos están rotos, y cada uno enseña su error y cuántas veces en la ventana", async () => {
    montar();

    const roto = within(await filaDe("ml_scoring"));
    expect(screen.getByText("1 paso falló en su última ejecución")).toBeInTheDocument();
    expect(roto.getByText("Error")).toBeInTheDocument();
    expect(roto.getByText(/ModelArtifactMismatch: el artefacto no coincide/)).toBeInTheDocument();
    expect(roto.getByText("7 de 23")).toBeInTheDocument();
    // La fecha de ese error ya es la de «Última ejecución»: no se repite.
    expect(roto.queryByText(/Último fallo/)).not.toBeInTheDocument();
  });

  it("un paso que ya no existe no se pinta como un fallo por arreglar", async () => {
    montar(resumen(0, [{ ...ROTO, tier: null }]));

    const retirado = await filaDe("ml_scoring");
    expect(within(retirado).getByText(/[Rr]etirado/)).toBeInTheDocument();
    // Ni la fila, ni la insignia, ni el recuento van en rojo.
    expect(retirado.outerHTML).not.toContain("destructive");
  });

  it("un paso que ya se recuperó dice de cuándo es el error que enseña", async () => {
    const ultimo_fallo = "2026-10-03T23:13:00+00:00";
    const ahora = "2026-10-09T06:25:00+00:00";
    const recuperado = { ultimo_estado: "ok", ultima_ejecucion: ahora, ultima_ok: ahora, ultimo_fallo, fallos: 6 };
    montar(resumen(0, [{ ...ROTO, ...recuperado }]));

    const sano = within(await filaDe("ml_scoring"));
    expect(sano.getByText("Bien")).toBeInTheDocument();
    expect(sano.getByText(/ModelArtifactMismatch: el artefacto no coincide/)).toBeInTheDocument();
    expect(sano.getByText(`Último fallo: ${formatDateTime(ultimo_fallo)}`)).toBeInTheDocument();
  });

  it.each([
    ["que no tocaba correr", "retention_cleanup", "No tocaba"],
    ["sin ninguna fila", "drift_checks", "Sin ejecuciones"],
  ])("un paso %s se dice, y no como fallo", async (_caso, nombre, estado) => {
    montar();

    const fila = within(await filaDe(nombre));
    expect(fila.getByText(estado)).toBeInTheDocument();
    expect(fila.queryByText("Error")).not.toBeInTheDocument();
  });

  it("con todo en orden no pinta aviso: ya lo dice la tira de salud", async () => {
    montar(resumen(0, SIN_FALLO));

    await screen.findByText("drift_checks");
    expect(screen.queryByText(/en su última ejecución/)).not.toBeInTheDocument();
  });

  it("enseña la cola de trabajos a demanda con su último fallo", async () => {
    montar();

    const trabajo = within(await filaDe("Ficha del pliego"));
    expect(trabajo.getByText("11")).toBeInTheDocument();
    expect(trabajo.getByText(/no referencia ningún pliego descargable/)).toBeInTheDocument();
  });

  it("con la consulta caída dice que falló, no que no hay pasos", async () => {
    montar(fallo());

    expect(await screen.findByText("No se pudieron cargar las ejecuciones")).toBeInTheDocument();
    expect(screen.queryByText("Pasos del cierre")).not.toBeInTheDocument();
  });

  it("no monta nada ni pide nada para quien no es administrador", async () => {
    const fetchMock = montar(undefined, false);

    expect(await screen.findByText("Acceso restringido")).toBeInTheDocument();
    expect(pedidas(fetchMock).every((url) => url === "/api/v1/auth/me")).toBe(true);
  });
});
