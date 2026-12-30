/**
 * Ficha de la oportunidad: lo que no se ve al entrar llega bajo demanda, y lo
 * que solo depende del id de la URL no espera al pursuit.
 *
 * Las piezas se doblan: aquí importa cuándo se descarga cada una (la factoría
 * de `vi.mock` corre la primera vez que algo importa el módulo) y con qué se
 * piden sus datos, no lo que pinta.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

const h = vi.hoisted(() => {
  const descargados = new Set<string>();
  return {
    descargados,
    params: { id: "9" },
    checklist: undefined as { requisitos_extraidos: number } | undefined,
    pursuit: { isPending: false, error: null as Error | null, data: undefined as unknown, refetch: () => undefined },
    /** Doble de un módulo diferido: anota su descarga y pinta su nombre. */
    diferido(nombre: string, componente: string) {
      descargados.add(nombre);
      return { [componente]: () => <p>{nombre}</p> };
    },
  };
});

vi.mock("next/navigation", () => ({ useParams: () => h.params }));
// El resto del módulo (reglas como `esTerminal`) es el real: lo usan el
// desplegable del formulario y la pestaña Precio.
vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  usePursuit: () => h.pursuit,
  useUpdatePursuit: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  useRolActivo: () => "owner",
  usePuedeEscribir: () => true,
  useOrganizationMembers: vi.fn(() => ({ data: [] })),
}));
vi.mock("@/hooks/use-etiquetas", () => ({
  useEtiquetasDe: vi.fn(() => ({ data: undefined })),
  useEtiquetas: vi.fn(),
}));
vi.mock("@/hooks/use-pursuit-checklist", () => ({
  usePursuitChecklist: vi.fn(() => ({ data: h.checklist })),
}));
vi.mock("@/hooks/use-pursuit-kit", () => ({
  usePursuitKit: vi.fn(() => ({ data: undefined })),
  useControlOferta: () => ({ consulta: { data: undefined, error: null }, guardar: {} }),
}));
vi.mock("@/lib/export", () => ({ triggerDownload: vi.fn() }));

// Lo que se pinta de entrada: estático, doblado a lo mínimo.
vi.mock("@/components/pursuits/pursuit-presenters", () => ({
  PursuitLoteBadge: () => null,
  loteEtiqueta: () => null,
  plazoVisual: () => null,
}));
vi.mock("@/components/pursuits/checklist-go-no-go", () => ({ ChecklistGoNoGo: () => <p>contraste</p> }));
vi.mock("@/components/pursuits/adjudicacion-detectada", () => ({ AdjudicacionDetectada: () => null }));
vi.mock("@/components/pursuits/pursuit-activity", () => ({ PursuitActivity: () => null }));
vi.mock("@/components/pursuits/kit-presentacion", () => ({ KitPresentacionPanel: () => null }));
vi.mock("@/components/etiquetas/etiquetas-objeto", () => ({ EtiquetasEditor: () => null }));
vi.mock("../_components/decision-comite", () => ({ DecisionComite: () => <p>decisión del comité</p> }));
vi.mock("../_components/ficha-datos", () => ({ FichaDatos: () => null }));
vi.mock("../_components/path-fases", () => ({ PathFases: () => null }));
vi.mock("../_components/proxima-accion", () => ({ ProximaAccion: () => null }));
vi.mock("../_components/salida-fase", () => ({ SalidaDeFase: () => <p>salida de fase</p> }));

vi.mock("@/components/pursuits/coste-margen", () => ({ CosteMargenPanel: () => null }));
vi.mock("@/components/pursuits/preguntas-organo", () => ({ PreguntasOrganoPanel: () => null }));
vi.mock("@/components/pursuits/adjuntos-panel", () => ({ AdjuntosPanel: () => null }));
vi.mock("../_components/matriz-go-no-go", () => h.diferido("matriz", "MatrizGoNoGo"));
vi.mock("@/components/pursuits/pursuit-editor", () => h.diferido("editor", "PursuitEditor"));
vi.mock("@/components/pursuits/expediente-panel", () => h.diferido("expediente", "ExpedientePanel"));
vi.mock("@/components/pursuits/tender-fact-sheet", () => h.diferido("ficha", "TenderFactSheetPanel"));
vi.mock("@/components/pliego/guion-oferta", () => h.diferido("guion", "GuionOfertaPanel"));
vi.mock("@/components/competencia-esperada", () => h.diferido("competencia", "CompetenciaEsperadaBlock"));
vi.mock("@/components/pursuits/price-scenarios", () => h.diferido("escenarios", "PriceScenariosPanel"));
vi.mock("@/components/pursuits/mi-baja", () => h.diferido("mi-baja", "MiBajaPanel"));
vi.mock("@/components/pliego/simulador-puntuacion", () => h.diferido("simulador", "SimuladorPuntuacion"));
vi.mock("@/components/pursuits/pursuit-comments", () => h.diferido("conversacion", "PursuitCommentsThread"));

import { useEtiquetas, useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useOrganizationMembers } from "@/hooks/use-organization";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { usePursuitKit } from "@/hooks/use-pursuit-kit";
import { FichaOportunidad } from "../_components/ficha-view";
import { oportunidad } from "../../__tests__/oportunidad";

// El primer import dinámico transforma el módulo: con la máquina cargada pasa
// de los 5 s por defecto, así que la espera y el test tienen margen propio.
const DESCARGA = { timeout: 15_000 };
const TEST_LENTO = { timeout: 30_000 };

beforeEach(() => {
  h.params.id = "9";
  h.checklist = undefined;
  h.pursuit.isPending = false;
  h.pursuit.error = null;
  h.pursuit.data = oportunidad();
});

describe("ficha de la oportunidad — pestañas bajo demanda", TEST_LENTO, () => {
  // Cada pieza se abre solo en su caso, así que «no descargado antes del clic»
  // no depende del orden. Un test nuevo que abra una rompe eso: va aquí dentro.
  it.each([
    ["el editor completo", /Editar todos los campos/, "editor"],
    ["la matriz ponderada", /Matriz ponderada/, "matriz"],
  ])("%s va plegado y no se descarga hasta desplegarlo", async (_pieza, nombre, modulo) => {
    render(<FichaOportunidad />);

    expect(screen.getByText("contraste")).toBeInTheDocument();
    const desplegar = screen.getByRole("button", { name: nombre });
    expect(desplegar).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(modulo)).toBeNull();
    expect(h.descargados.has(modulo)).toBe(false);

    fireEvent.click(desplegar);

    expect(desplegar).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText(modulo, {}, DESCARGA)).toBeInTheDocument();
  });

  it("una relectura que falla no tira la ficha; sin datos, sí sale el error", () => {
    h.pursuit.error = new Error("503");
    const { rerender } = render(<FichaOportunidad />);
    expect(screen.getByText("contraste")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("lo que ves puede ser antiguo");
    h.pursuit.data = undefined;
    rerender(<FichaOportunidad />);
    expect(screen.getByText("No se pudo abrir esta oportunidad")).toBeInTheDocument();
  });

  it("abre en el checklist: va antes que la decisión (D54)", () => {
    render(<FichaOportunidad />);

    const checklist = screen.getByText("contraste");
    const decision = screen.getByText("decisión del comité");
    expect(checklist.compareDocumentPosition(decision) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it.each([
    ["con requisitos que contrastar, el checklist abre", 6, true],
    ["sin ninguno, abre lo que falta para salir de la fase", 0, false],
  ])("%s", (_caso, requisitos_extraidos, checklistPrimero) => {
    h.checklist = { requisitos_extraidos };
    render(<FichaOportunidad />);

    const salida = screen.getByText("salida de fase");
    const detras = screen.getByText("contraste").compareDocumentPosition(salida) & Node.DOCUMENT_POSITION_FOLLOWING;
    expect(Boolean(detras)).toBe(checklistPrimero);
  });

  it("el contenido es el panel de su pestaña, y la pestaña apunta a él", () => {
    render(<FichaOportunidad />);

    const pestana = screen.getByRole("tab", { name: "Resumen" });
    const panel = screen.getByRole("tabpanel", { name: "Resumen" });
    expect(pestana).toHaveAttribute("aria-controls", panel.id);
    // Solo la activa está en el orden de tabulación.
    expect(pestana).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tab", { name: "Pliego" })).toHaveAttribute("tabindex", "-1");
  });

  it.each([
    ["Expediente", ["expediente"]],
    ["Pliego", ["ficha", "guion"]],
    ["Precio", ["competencia", "escenarios", "mi-baja", "simulador"]],
    ["Conversación", ["conversacion"]],
  ])("la pestaña %s no se descarga hasta abrirla", async (nombre, modulos) => {
    render(<FichaOportunidad />);
    for (const modulo of modulos) expect(h.descargados.has(modulo)).toBe(false);
    expect(usePursuitChecklist).toHaveBeenCalledWith(9);

    vi.mocked(usePursuitChecklist).mockClear();
    fireEvent.click(screen.getByRole("tab", { name: nombre }));

    for (const modulo of modulos) expect(await screen.findByText(modulo, {}, DESCARGA)).toBeInTheDocument();
    // Resumen ya no está montado, ni se observa lo que solo pinta él.
    expect(screen.queryByText("contraste")).toBeNull();
    expect(usePursuitChecklist).not.toHaveBeenCalled();
  });
});

describe("ficha de la oportunidad — sin cascada", () => {
  beforeEach(() => {
    h.pursuit.isPending = true;
    h.pursuit.data = undefined;
  });

  it("mientras llega el pursuit ya se piden contraste, kit, etiquetas y miembros con el id de la URL", () => {
    render(<FichaOportunidad />);

    expect(usePursuitChecklist).toHaveBeenCalledWith(9);
    expect(usePursuitKit).toHaveBeenCalledWith(9);
    expect(useEtiquetas).toHaveBeenCalled();
    expect(useEtiquetasDe).toHaveBeenLastCalledWith("oportunidad", ["9"]);
    // Los miembros, de la organización activa: con ella se pregunta por el pursuit.
    expect(useOrganizationMembers).toHaveBeenLastCalledWith(7);
  });

  it("un id que no es de oportunidad no adelanta nada", () => {
    h.params.id = "no-es-un-id";
    render(<FichaOportunidad />);

    expect(usePursuitChecklist).not.toHaveBeenCalled();
    expect(usePursuitKit).not.toHaveBeenCalled();
    expect(useEtiquetasDe).toHaveBeenLastCalledWith("oportunidad", []);
  });
});
