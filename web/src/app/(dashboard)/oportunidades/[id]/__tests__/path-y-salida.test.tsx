import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";
import { ApiError } from "@/lib/api-client";
import { diaISO } from "@/lib/utils";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { PathFases } from "../_components/path-fases";
import { RevisionOferta } from "../_components/revision-oferta";
import { SalidaDeFase } from "../_components/salida-fase";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const revision = vi.hoisted(() => ({
  guardar: vi.fn(),
  escribe: true,
  extra: {} as object,
  error: null as Error | null,
  sinControl: null as Error | null,
  releyendo: false,
  pedido: vi.fn(),
}));
vi.mock("@/hooks/use-organization", () => ({
  usePuedeEscribir: () => revision.escribe,
  useOrganizationMembers: () => ({ data: [] }),
}));
vi.mock("@/hooks/use-pursuit-kit", () => ({
  useControlOferta: (...args: unknown[]) => {
    revision.pedido(...args);
    return {
      consulta: {
        error: revision.sinControl,
        isFetching: revision.releyendo,
        data: revision.sinControl
          ? undefined
          : {
              revision: 3,
              huella: "a".repeat(64),
              bloqueos: ["Falta precio"],
              avisos: [],
              revisar: true,
              adjuntos: [{ id: 8, nombre: "oferta.pdf" }],
              historial: [],
              ...revision.extra,
            },
      },
      guardar: { mutate: revision.guardar, error: revision.error },
    };
  },
  usePursuitKit: () => ({ data: undefined }),
  resumenKit: () => ({ listos: 0, total: 0 }),
}));
vi.mock("@/hooks/use-pursuit-checklist", () => ({ usePursuitChecklist: () => ({ data: undefined }) }));

const mutate = vi.fn();
const mutateAsync = vi.fn(() => Promise.resolve());
vi.mock("@/hooks/use-pursuits", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-pursuits")>();
  return {
    ...actual,
    usePursuit: () => ({ data: undefined }),
    useUpdatePursuit: (_id: number, _meta?: object, alAceptar?: () => void) => ({
      mutate,
      mutateAsync: (...args: Parameters<typeof mutateAsync>) => mutateAsync(...args).then(alAceptar),
      isPending: false,
    }),
  };
});

const base = {
  id: 9,
  organization_id: 7,
  licitacion_id: "2026/0410",
  tender_title: "Plataforma de gestión documental",
  status: "go_no_go",
  decision: "pending",
  decision_reason: null,
  outcome: "pending",
  offer_price_eur: null,
  responsible_user_id: null,
  next_action: null,
  awarded_amount_eur: null,
  adjudicacion: null,
  version: 4,
} as unknown as Pursuit;

const en = (cambios: Partial<Pursuit>): Pursuit => ({ ...base, ...cambios }) as Pursuit;

// El diálogo de cierre entra por `next/dynamic`. Su import en frío se paga
// aquí, con margen propio: dentro del test competía con sus 5 s por defecto
// (el mismo plazo que su `findBy`), y en una máquina cargada los perdía.
beforeAll(async () => {
  await import("../../_components/dialogo-cierre");
  await import("../../_components/dialogo-presentada");
}, 120_000);

describe("PathFases", () => {
  it("marca la fase actual como paso en curso", () => {
    render(<PathFases pursuit={en({ status: "preparing", decision: "go" })} />);
    const actual = screen.getAllByRole("listitem").find((li) => li.getAttribute("aria-current") === "step");
    expect(actual).toHaveTextContent("Preparando oferta");
  });

  it("cerrada, la última casilla nombra el resultado", () => {
    render(<PathFases pursuit={en({ status: "won", decision: "go", outcome: "won" })} />);
    const casillas = screen.getAllByRole("listitem");
    expect(casillas[casillas.length - 1]).toHaveTextContent("Ganada");
    expect(screen.queryByText("Cerrada")).not.toBeInTheDocument();
  });
});

describe("Revisión de oferta", () => {
  afterEach(() => {
    revision.sinControl = null;
  });

  it("no traslada la comprobación de firma a otra versión", () => {
    render(<RevisionOferta pursuit={en({ status: "preparing" })} abierta onAlternar={vi.fn()} />);
    const version = screen.getByRole("combobox");
    const firma = screen.getByLabelText(/comprobado la firma/);
    fireEvent.change(version, { target: { value: "8" } });
    fireEvent.click(firma);
    expect(firma).toBeChecked();
    fireEvent.change(version, { target: { value: "" } });
    expect(firma).not.toBeChecked();
  });

  it("confirma la versión que se ha revisado sin confundir cero y ausencia", () => {
    render(<RevisionOferta pursuit={en({ status: "preparing" })} abierta onAlternar={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("Ha cambiado la oferta");
    fireEvent.change(screen.getByLabelText("Horas de preventa"), { target: { value: "0" } });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "8" } });
    fireEvent.click(screen.getByLabelText(/comprobado la firma/));
    fireEvent.change(screen.getByLabelText(/Excepción/), { target: { value: "Importe en el anexo" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirmar revisión" }));
    expect(revision.guardar).toHaveBeenCalledWith(
      {
        confirmar: true,
        doble: false,
        segunda: false,
        evidencias: {},
        supuesto: null,
        revision: 3,
        huella: "a".repeat(64),
        oferta_id: 8,
        justificante_id: null,
        horas: 0,
        coste_eur: null,
        coste_real_eur: null,
        firma: true,
        excepcion: "Importe en el anexo",
      },
      expect.anything(),
    );
  });

  it("plegada, dice que no se pudo comprobar si el control falla", () => {
    revision.sinControl = new Error("500");
    const { rerender } = render(
      <RevisionOferta pursuit={en({ status: "preparing" })} abierta={false} onAlternar={vi.fn()} />,
    );
    expect(screen.getByText(/No se pudo comprobar la revisión/)).toBeInTheDocument();
    // Fuera de preparación y presentada el control no se pide: no hay nada que avisar.
    rerender(<RevisionOferta pursuit={en({ status: "qualifying" })} abierta={false} onAlternar={vi.fn()} />);
    expect(screen.queryByText(/No se pudo comprobar la revisión/)).not.toBeInTheDocument();
    expect(revision.pedido).toHaveBeenLastCalledWith(expect.anything(), false);
  });

  it("lo escrito sobrevive al cambio de fase", () => {
    const { rerender } = render(<RevisionOferta pursuit={en({ status: "go_no_go" })} abierta onAlternar={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Horas de preventa"), { target: { value: "12" } });
    rerender(<RevisionOferta pursuit={en({ status: "preparing" })} abierta onAlternar={vi.fn()} />);
    expect(screen.getByLabelText("Horas de preventa")).toHaveValue(12);
  });

  it("permite consultar, pero no confirmar, con rol de lectura", () => {
    revision.escribe = false;
    render(<RevisionOferta pursuit={en({ status: "preparing" })} abierta onAlternar={vi.fn()} />);
    expect(screen.getByLabelText("Horas de preventa")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Confirmar revisión" })).not.toBeInTheDocument();
    revision.escribe = true;
  });

  it("si la API rechaza la revisión, dice qué falta y no un aviso de filtros", () => {
    revision.error = new ApiError(422, "Comprueba la firma y marca su casilla.", undefined, "PUT /kit/control");
    render(<RevisionOferta pursuit={en({ status: "preparing" })} abierta onAlternar={vi.fn()} />);
    expect(screen.getByText("Comprueba la firma y marca su casilla.")).toBeInTheDocument();
    expect(screen.queryByText(/filtro/)).not.toBeInTheDocument();
    revision.error = null;
  });

  it("el historial nombra requisitos y archivos, también los que ya no están", () => {
    revision.extra = {
      requisitos: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a" }],
      historial: [
        {
          revision: 3,
          created_at: "2026-10-01T10:00:00Z",
          confirmada: true,
          firma: true,
          oferta_id: 8,
          justificante_id: 5,
          evidencias: { "0:deuc": 8, "3:memoria-técnica": 5 },
        },
      ],
    };
    render(<RevisionOferta pursuit={en({ status: "preparing" })} abierta onAlternar={vi.fn()} />);
    fireEvent.click(screen.getByText(/Historial de revisiones/));
    expect(screen.getByText("DEUC: oferta.pdf · #8")).toBeInTheDocument();
    expect(screen.getByText("memoria técnica: archivo no disponible · #5")).toBeInTheDocument();
    expect(screen.getByText(/oferta: oferta\.pdf · #8 · justificante: archivo no disponible · #5/)).toBeInTheDocument();
    revision.extra = {};
  });

  it("con doble revisión pendiente, validar como segunda persona no es lo mismo que reiniciarla", () => {
    revision.extra = {
      pendiente_segunda: true,
      revisar: false,
      historial: [{ revision: 3, created_at: "2026-10-01T10:00:00Z", confirmada: true, doble: true, evidencias: {} }],
    };
    render(<RevisionOferta pursuit={en({ status: "preparing" })} abierta onAlternar={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("Pendiente de revisión por otra persona");
    // Una vez exigida no se quita. Y una casilla deshabilitada no viaja en el
    // formulario: `doble` tiene que salir de la última revisión.
    const casilla = screen.getByLabelText("Exigir dos revisores distintos");
    expect(casilla).toBeChecked();
    expect(casilla).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Validar como segunda persona" }));
    expect(revision.guardar).toHaveBeenLastCalledWith(
      expect.objectContaining({ confirmar: true, segunda: true, doble: true }),
      expect.anything(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Reiniciar revisión" }));
    expect(revision.guardar).toHaveBeenLastCalledWith(
      expect.objectContaining({ confirmar: true, segunda: false, doble: true }),
      expect.anything(),
    );
    revision.extra = {};
  });

  it("plegada, dice cómo está la revisión y qué la bloquea", () => {
    const alternar = vi.fn();
    render(<RevisionOferta pursuit={en({ status: "preparing" })} abierta={false} onAlternar={alternar} />);
    const fila = screen.getByRole("button", {
      name: /Control de entrega y preventa.*Ha cambiado la oferta/,
    });
    expect(fila).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText(/Un bloqueo.*Falta precio/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Horas de preventa")).not.toBeInTheDocument();
    fireEvent.click(fila);
    expect(alternar).toHaveBeenCalledWith(true);
  });
});

describe("SalidaDeFase", () => {
  afterEach(() => {
    revision.extra = {};
    revision.releyendo = false;
  });

  it("no deja empezar la oferta sin GO, y dice qué falta", () => {
    render(<SalidaDeFase pursuit={en({ status: "go_no_go" })} />);
    expect(screen.getByRole("button", { name: /Empezar la oferta/ })).toBeDisabled();
    expect(screen.getByText("Preparar o presentar una oferta exige la decisión GO.")).toBeInTheDocument();
  });

  it("con el GO y su motivo, avanza con la versión que tenía", () => {
    mutate.mockClear();
    render(
      <SalidaDeFase pursuit={en({ status: "go_no_go", decision: "go", decision_reason: "Encaja con la práctica" })} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Empezar la oferta/ }));
    expect(mutate).toHaveBeenCalledWith({ status: "preparing", expected_version: 4 }, expect.anything());
  });

  it("cada paso pendiente lleva a donde se completa; los hechos y los de fuera, no", () => {
    const onCompletar = vi.fn();
    render(
      <SalidaDeFase
        pursuit={en({ status: "identified", tender_deadline: null } as Partial<Pursuit>)}
        onCompletar={onCompletar}
      />,
    );

    // El nombre empieza por el verbo visible y dice de qué paso es.
    fireEvent.click(screen.getByRole("button", { name: "Asignar: Responsable asignado" }));
    expect(onCompletar).toHaveBeenLastCalledWith("responsable");
    fireEvent.click(screen.getByRole("button", { name: "Añadir: Próxima acción planificada" }));
    expect(onCompletar).toHaveBeenLastCalledWith("proxima");
    // La fecha límite la publica el órgano: pendiente, pero sin botón.
    expect(screen.queryByRole("button", { name: /Fecha límite conocida/ })).not.toBeInTheDocument();
  });

  it("sin a quién avisar no pinta botones de completar", () => {
    render(<SalidaDeFase pursuit={en({ status: "identified" })} />);
    expect(screen.queryByRole("button", { name: /^Asignar/ })).not.toBeInTheDocument();
  });

  it("los bloqueos que no son un paso se cuentan en una línea que lleva al control", () => {
    const onCompletar = vi.fn();
    render(
      <SalidaDeFase
        pursuit={en({ status: "preparing", decision: "go", decision_reason: "Encaja" })}
        onCompletar={onCompletar}
      />,
    );
    expect(screen.getByText("Un bloqueo más en Control de entrega")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver el control" }));
    expect(onCompletar).toHaveBeenCalledWith("entrega");
  });

  it("marcar presentada pregunta antes de mandar nada, y manda la fecha con la fase", async () => {
    mutate.mockClear();
    render(
      <QueryClientProvider client={crearQueryClientDePrueba()}>
        <SalidaDeFase pursuit={en({ status: "preparing", decision: "go", decision_reason: "Encaja" })} />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Marcar presentada" }));

    const dialogo = within(await screen.findByRole("dialog", {}, { timeout: 5000 }));
    expect(dialogo.getByText("Falta precio")).toBeInTheDocument();
    expect(mutate).not.toHaveBeenCalled();
    expect(mutateAsync).not.toHaveBeenCalled();

    fireEvent.click(dialogo.getByRole("button", { name: "Marcar presentada" }));
    expect(mutateAsync).toHaveBeenCalledWith({
      status: "submitted",
      fecha_presentacion: diaISO(),
      expected_version: 4,
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("si otra persona la presenta con el diálogo abierto, lo dice en vez de cerrarse", async () => {
    const cliente = crearQueryClientDePrueba();
    const ficha = (cambios: Partial<Pursuit>) => (
      <QueryClientProvider client={cliente}>
        <SalidaDeFase pursuit={en({ decision: "go", decision_reason: "Encaja", ...cambios })} />
      </QueryClientProvider>
    );
    const { rerender } = render(ficha({ status: "preparing" }));
    fireEvent.click(screen.getByRole("button", { name: "Marcar presentada" }));
    const dialogo = within(await screen.findByRole("dialog", {}, { timeout: 5000 }));

    rerender(ficha({ status: "submitted", version: 5 }));
    expect(dialogo.getByText(/ya la ha movido: está en «Presentada»/)).toBeInTheDocument();
    expect(dialogo.queryByRole("button", { name: "Marcar presentada" })).not.toBeInTheDocument();
  });

  it("al completar el kit no saca un bloqueo que el control aún no ha releído", () => {
    revision.extra = {
      bloqueos: ["SOBRE A · DEUC: pendiente (sin asignar)."],
      requisitos: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: false }],
    };
    const ficha = <SalidaDeFase pursuit={en({ status: "preparing", decision: "go", decision_reason: "Encaja" })} />;
    const { rerender } = render(ficha);
    expect(screen.getByText(/Un bloqueo más/)).toBeInTheDocument();
    revision.releyendo = true;
    rerender(<div>{ficha}</div>);
    expect(screen.queryByText(/Un bloqueo más/)).not.toBeInTheDocument();
  });

  // El diálogo se carga bajo demanda (`next/dynamic`), para no meter el
  // `Dialog` de Radix en el First Load de la ruta: por eso se espera.
  it("desde Presentada, la salida es registrar el resultado y abre el diálogo", async () => {
    render(<SalidaDeFase pursuit={en({ status: "submitted", decision: "go" })} />);
    fireEvent.click(screen.getByRole("button", { name: "Registrar resultado" }));
    expect(await screen.findByText("Cerrar la oportunidad", {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
