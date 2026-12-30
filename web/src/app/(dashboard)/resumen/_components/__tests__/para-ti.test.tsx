import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { RadarTender, ScoringSignals } from "@/hooks/use-radar";

/**
 * «Para ti» es la bandeja del Radar recortada: mismo ranking, mismo orden, y
 * fuera lo que ya sigues. No reordena ni tría: eso es del Radar.
 */

const radarState: {
  data?: { items: RadarTender[]; signals: ScoringSignals | null; total?: number };
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
} = { data: undefined, isLoading: false, error: null, refetch: vi.fn() };
const seguidas = { ids: new Set<string>() };
const tecnologia = vi.fn();

vi.mock("@/hooks/use-radar", () => ({
  useRadar: (valor: string | null) => {
    tecnologia(valor);
    return radarState;
  },
}));
vi.mock("@/hooks/use-seguimiento", () => ({ useSeguimiento: () => seguidas }));
vi.mock("@/lib/filters", () => ({ useFilters: () => ({ tecnologias: ["SAP", "Salesforce"] }) }));
vi.mock("@/components/ficha/enlace-ficha", () => ({
  EnlaceFicha: ({ idExterno, children }: { idExterno: string; children: React.ReactNode }) => (
    <a href={`/detalle?lic=${idExterno}`}>{children}</a>
  ),
}));

import { ParaTi, VISIBLES_PARA_TI } from "../para-ti";

function senal(id: string, score: number, band = "Caliente"): RadarTender {
  return {
    id_externo: id,
    titulo: `Licencias ${id}`,
    score,
    band,
    organo_contratacion: "EJIE",
    ccaa: "País Vasco",
    importe: 2_900_000,
    tecnologia: "SAP",
  } as RadarTender;
}

beforeEach(() => {
  seguidas.ids = new Set();
  radarState.error = null;
  radarState.isLoading = false;
  radarState.data = {
    items: [
      senal("A", 77),
      senal("B", 76),
      senal("C", 75),
      senal("D", 69, "Atractiva"),
      senal("E", 64),
      senal("F", 60),
      senal("G", 55),
      senal("H", 52),
      senal("I", 50),
    ],
    signals: null,
  };
});

describe("ParaTi", () => {
  it("pinta las primeras de la bandeja en el orden del backend, con la tecnología del ámbito", () => {
    render(<ParaTi />);
    const filas = within(screen.getByRole("list")).getAllByRole("link");
    expect(filas).toHaveLength(VISIBLES_PARA_TI);
    expect(filas.map((fila) => fila.getAttribute("href"))).toEqual(
      ["A", "B", "C", "D", "E", "F", "G"].map((id) => `/detalle?lic=${id}`),
    );
    // La banda no va solo en el color de la cota: el lector la oye.
    expect(filas[3]).toHaveTextContent("69 Atractiva.");
    expect(tecnologia).toHaveBeenLastCalledWith("SAP");
    expect(screen.getByText("9 por revisar en tu bandeja · por score")).toBeInTheDocument();
  });

  it("deja fuera lo que ya sigues, como la bandeja del Radar", () => {
    seguidas.ids = new Set(["A"]);
    render(<ParaTi />);
    expect(screen.queryByText("Licencias A")).toBeNull();
    expect(screen.getByText("8 por revisar en tu bandeja · por score")).toBeInTheDocument();
  });

  it("si el ranking llega recortado, dice de cuántas y no lo da por todo lo pendiente", () => {
    radarState.data!.total = 765;
    render(<ParaTi />);
    expect(screen.getByText("Las mejores de 765 en tu Radar · por score")).toBeInTheDocument();
    expect(screen.queryByText(/por revisar en tu bandeja/)).toBeNull();
  });

  it("si ya sigues todas las que llegaron recortadas, no dice que no quede nada", () => {
    radarState.data!.total = 765;
    seguidas.ids = new Set(["A", "B", "C", "D", "E", "F", "G", "H", "I"]);
    render(<ParaTi />);
    expect(screen.getByText("Ya sigues las 9 mejores")).toBeInTheDocument();
    expect(screen.queryByText("Nada por revisar en tu bandeja")).toBeNull();
  });

  it("con la bandeja vacía lo dice y no pinta filas", () => {
    radarState.data = { items: [], signals: null };
    render(<ParaTi />);
    expect(screen.getByText("Nada por revisar en tu bandeja")).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("solo avisa de que falta el perfil cuando el backend lo dice", () => {
    const signals = { afinidad_origen: "organizacion", perfil: "ok" } as ScoringSignals;
    radarState.data = { items: [senal("A", 77)], signals };
    const { rerender } = render(<ParaTi />);
    expect(screen.queryByRole("link", { name: "Completar mi perfil" })).toBeNull();

    radarState.data = { items: [senal("A", 77)], signals: { ...signals, afinidad_origen: "ninguno" } };
    rerender(<ParaTi />);
    expect(screen.getByRole("link", { name: "Completar mi perfil" })).toHaveAttribute("href", "/mi-perfil");

    // Si ya lo pide un paso de la banda de inicio, aquí no se repite.
    rerender(<ParaTi avisarSinPerfil={false} />);
    expect(screen.queryByRole("link", { name: "Completar mi perfil" })).toBeNull();
  });
});
