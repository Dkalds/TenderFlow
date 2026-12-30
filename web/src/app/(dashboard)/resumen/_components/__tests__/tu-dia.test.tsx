import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { PipelineAgenda, PipelineAgendaItem } from "@/hooks/use-pursuits";

/**
 * «Tu día» enseña lo mismo que la Agenda, recortado a la semana: los mismos
 * contadores y los mismos tramos, que calcula la API. Este suite fija que lo
 * que la Agenda dejó de pintar como urgente tampoco lo sea aquí —un plazo que
 * ya pasó no es trabajo de esta semana— y que no se queda sin decir.
 */

const agendaState: { data?: PipelineAgenda; isPending: boolean; error: unknown; refetch: () => void } = {
  data: undefined,
  isPending: false,
  error: null,
  refetch: vi.fn(),
};
vi.mock("@/hooks/use-pursuits", () => ({
  usePipelineAgenda: () => agendaState,
}));
vi.mock("@/lib/filters", () => ({
  useFilters: () => ({ tecnologias: [], ccaas: [] }),
}));

import { TuDia } from "../tu-dia";

function item(overrides: Partial<PipelineAgendaItem>): PipelineAgendaItem {
  return {
    kind: "pursuit",
    due_kind: "plazo",
    urgencia: "semana",
    banda: "semana",
    dias_restantes: 3,
    licitacion_id: "EXP-1",
    pursuit_id: 11,
    titulo: "Mantenimiento S/4",
    organo: "Junta de Andalucía",
    importe_eur: 940_000,
    ...overrides,
  } as PipelineAgendaItem;
}

const PASADO = item({
  urgencia: "vencida",
  banda: "plazo_pasado",
  dias_restantes: -12,
  licitacion_id: "EXP-9",
  pursuit_id: 19,
  titulo: "Soporte Basis del SMS",
});

function payload(overrides: Partial<PipelineAgenda> = {}): PipelineAgenda {
  return {
    organization_id: 3,
    solo_mios: false,
    items: [item({})],
    // Los de siempre cuentan lo vencido; los de la franja, no.
    kpis: {
      vence_semana: 6,
      vence_semana_importe_eur: 6_800_000,
      go_no_go_pendientes: 7,
      sin_proxima_accion: 7,
      senales_nuevas: 0,
      acciones_hoy: 0,
      relicitaciones_abiertas: 0,
    },
    contadores: {
      plazo_semana: 1,
      plazo_semana_importe_eur: 940_000,
      accion_vencida: 0,
      go_no_go: 2,
      sin_paso: 2,
      plazo_pasado: 5,
    },
    reglas_activas: 0,
    pursuits_total: 7,
    pursuits_truncados: false,
    senales_truncadas: false,
    tareas_truncadas: false,
    renovaciones_horizonte_meses: 6,
    ...overrides,
  };
}

/** El titular, por su texto entero: «Go/No-Go» va en un `span` que no se parte. */
function titular(texto: string): HTMLElement {
  return screen.getByText((_, nodo) => nodo?.tagName === "P" && nodo.textContent === texto);
}

/** Con esto pendiente y nada más, para fijar qué encabeza la pantalla. */
function soloPendiente(contadores: Partial<NonNullable<PipelineAgenda["contadores"]>>): PipelineAgenda {
  return payload({
    contadores: {
      plazo_semana: 0,
      plazo_semana_importe_eur: 0,
      accion_vencida: 0,
      go_no_go: 0,
      sin_paso: 0,
      plazo_pasado: 0,
      ...contadores,
    },
  });
}

beforeEach(() => {
  agendaState.data = payload();
  agendaState.isPending = false;
  agendaState.error = null;
});

describe("TuDia", () => {
  it("cuenta lo que todavía se puede hacer, no lo que ya pasó", () => {
    render(<TuDia />);

    expect(screen.getByText(/1 oferta por presentar en 7 días \(940 mil € en juego\)/)).toBeInTheDocument();
    expect(titular("2 decisiones Go/No-Go pendientes")).toBeInTheDocument();
    expect(screen.getByText("2 oportunidades sin próxima acción")).toBeInTheDocument();
  });

  it("el titular es lo primero que atender y lleva la única acción; el resto enlaza a su filtro", () => {
    render(<TuDia />);

    expect(screen.getByRole("link", { name: "Decidir ahora" })).toHaveAttribute("href", "/mi-pipeline?filtro=go_no_go");
    // El titular no se repite debajo.
    expect(titular("2 decisiones Go/No-Go pendientes").closest("a")).toBeNull();
    expect(screen.getByRole("link", { name: /por presentar en 7 días/ })).toHaveAttribute(
      "href",
      "/mi-pipeline?filtro=plazo_semana",
    );
    expect(screen.getByRole("link", { name: "2 oportunidades sin próxima acción" })).toHaveAttribute(
      "href",
      "/mi-pipeline?filtro=sin_paso",
    );
  });

  it("sin Go/No-Go por decidir, encabeza lo siguiente", () => {
    agendaState.data = soloPendiente({ accion_vencida: 3, sin_paso: 1 });
    render(<TuDia />);

    expect(screen.getByText("3 acciones de hoy o vencidas").closest("a")).toBeNull();
    expect(screen.getByRole("link", { name: "Ver las acciones" })).toHaveAttribute(
      "href",
      "/mi-pipeline?filtro=accion_vencida",
    );
  });

  it("una oferta sin importe declarado no dice que hay 0 € en juego", () => {
    agendaState.data = soloPendiente({ plazo_semana: 1, plazo_semana_importe_eur: 0 });
    render(<TuDia />);

    expect(screen.getByText("1 oferta por presentar en 7 días")).toBeInTheDocument();
    expect(screen.queryByText(/0\s*€/)).toBeNull();
  });

  it("lo que está a cero no se escribe en la línea de la semana", () => {
    const base = payload();
    agendaState.data = {
      ...base,
      items: [item({})],
      contadores: { ...base.contadores!, plazo_semana: 0, accion_vencida: 1 },
    };
    render(<TuDia />);

    expect(screen.getByText("1 acción de hoy o vencida")).toBeInTheDocument();
    expect(screen.queryByText(/por presentar/)).toBeNull();
  });

  it("la semana abre plegada y se despliega bajo demanda", () => {
    agendaState.data = payload({ items: [item({})] });
    render(<TuDia />);

    const boton = screen.getByRole("button", { name: /Ver la semana · 1/ });
    expect(boton).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: /Mantenimiento S\/4/ })).toBeNull();

    fireEvent.click(boton);
    expect(screen.getByRole("button", { name: "Ocultar la semana" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: /Mantenimiento S\/4/ })).toBeInTheDocument();
  });

  it("un plazo pasado no entra en la semana como vencido", () => {
    agendaState.data = payload({ items: [item({}), PASADO] });
    render(<TuDia />);
    fireEvent.click(screen.getByRole("button", { name: /Ver la semana/ }));

    expect(screen.getByRole("link", { name: /Mantenimiento S\/4/ })).toBeInTheDocument();
    expect(screen.queryByText("Soporte Basis del SMS")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Vencido" })).toBeNull();
  });

  it("pero lo dice, y lleva a cerrarlos en la agenda", () => {
    render(<TuDia />);

    expect(screen.getByText(/5 oportunidades siguen abiertas y ya no admiten oferta/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cerrarlas en la agenda" })).toHaveAttribute(
      "href",
      "/mi-pipeline?filtro=plazo_pasado",
    );
  });

  it("con una sola, la frase va en singular", () => {
    agendaState.data = payload({
      contadores: { ...payload().contadores!, plazo_pasado: 1 },
    });
    render(<TuDia />);

    expect(screen.getByText(/1 oportunidad sigue abierta y ya no admite oferta/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cerrarla en la agenda" })).toBeInTheDocument();
  });

  it("sin plazos pasados no hay aviso", () => {
    agendaState.data = payload({
      contadores: { ...payload().contadores!, plazo_pasado: 0 },
    });
    render(<TuDia />);

    expect(screen.queryByText(/ya no admite/)).toBeNull();
  });

  it("con una API que aún no manda la franja, enseña los contadores de siempre", () => {
    agendaState.data = payload({ contadores: undefined });
    render(<TuDia />);

    expect(screen.getByText(/6 ofertas por presentar en 7 días/)).toBeInTheDocument();
    expect(titular("7 decisiones Go/No-Go pendientes")).toBeInTheDocument();
  });

  it("la tira de días pone cada compromiso en su día", () => {
    agendaState.data = payload({ items: [item({})] });
    render(<TuDia />);

    const dias = within(screen.getByRole("list", { name: "Próximos 7 días" })).getAllByRole("listitem");
    expect(dias).toHaveLength(8);
    expect(dias.filter((dia) => /: 1 compromiso$/.test(dia.textContent ?? ""))).toHaveLength(1);
  });

  it("sin nada pendiente es una frase, sin cifras a cero ni tira de días", () => {
    agendaState.data = payload({
      items: [],
      contadores: {
        plazo_semana: 0,
        plazo_semana_importe_eur: 0,
        accion_vencida: 0,
        go_no_go: 0,
        sin_paso: 0,
        plazo_pasado: 0,
      },
    });
    render(<TuDia />);

    expect(screen.getByText("Nada pendiente esta semana.")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/Go\/No-Go pendiente/);
    expect(screen.queryByRole("list", { name: "Próximos 7 días" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Buscar oportunidades en el Radar/ })).toHaveAttribute("href", "/radar");
  });

  it("con la lista recortada no dice que no hay nada: avisa de que faltan", () => {
    agendaState.data = payload({
      items: [],
      pursuits_truncados: true,
      contadores: {
        plazo_semana: 0,
        plazo_semana_importe_eur: 0,
        accion_vencida: 0,
        go_no_go: 0,
        sin_paso: 0,
        plazo_pasado: 0,
      },
    });
    render(<TuDia />);

    expect(screen.queryByText("Nada pendiente esta semana.")).not.toBeInTheDocument();
    expect(screen.getByText(/Hay más compromisos de los que caben en la lista/)).toBeInTheDocument();
  });

  it("un plazo del pliego calculado lo dice y nombra su licitación", () => {
    const consultas = {
      clave: "consultas-1",
      tipo: "consultas" as const,
      nombre: "Fin de consultas",
      texto: "Hasta 6 días antes",
      origen_fecha: "calculada" as const,
      explicacion: "Calculada: 6 días naturales antes.",
      cita: null,
      expediente_pliego: "EXP-1",
    };
    agendaState.data = payload({
      items: [
        item({ kind: "hito", due_kind: "hito_pliego", hito: consultas }),
        // Sin fecha no es de ningún día: ni sale ni se cuenta.
        item({
          kind: "hito",
          due_kind: "hito_pliego",
          urgencia: "sin_fecha",
          dias_restantes: null,
          hito: { ...consultas, clave: "muestras-1", nombre: "Muestras", origen_fecha: null },
        }),
      ],
    });
    render(<TuDia />);
    fireEvent.click(screen.getByRole("button", { name: "Ver la semana · 1" }));

    const tarjeta = screen.getByRole("link", { name: /Fin de consultas/ });
    expect(within(tarjeta).getByText("Calculada")).toBeInTheDocument();
    expect(within(tarjeta).getByText("Mantenimiento S/4")).toBeInTheDocument();
  });

  it("con un plazo pasado no se resume:el aviso de cerrarlo sigue saliendo", () => {
    agendaState.data = payload({
      items: [PASADO],
      contadores: {
        plazo_semana: 0,
        plazo_semana_importe_eur: 0,
        accion_vencida: 0,
        go_no_go: 0,
        sin_paso: 0,
        plazo_pasado: 1,
      },
    });
    render(<TuDia />);

    expect(screen.queryByText("Nada pendiente esta semana.")).not.toBeInTheDocument();
    expect(screen.getByText("1 oportunidad sigue abierta y ya no admite oferta.")).toBeInTheDocument();
  });
});
