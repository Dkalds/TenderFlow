/**
 * «Tu día» enseña lo mismo que la Agenda, recortado a la semana: un plazo que
 * ya pasó no es trabajo de esta semana, pero tampoco se queda sin decir.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { PipelineAgenda, PipelineAgendaItem } from "@/hooks/use-pursuits";
import { TuDia } from "../tu-dia";

let agenda: Partial<PipelineAgenda>;
vi.mock("@/hooks/use-pursuits", () => ({
  usePipelineAgenda: () => ({ data: agenda, isPending: false, error: null, refetch: vi.fn() }),
}));
vi.mock("@/lib/filters", () => ({ useFilters: () => ({ tecnologias: [], ccaas: [] }) }));

const ITEM = {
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
} as PipelineAgendaItem;
const PASADO: PipelineAgendaItem = {
  ...ITEM,
  urgencia: "vencida",
  banda: "plazo_pasado",
  dias_restantes: -12,
  licitacion_id: "EXP-9",
  pursuit_id: 19,
  titulo: "Soporte Basis del SMS",
};
const A_CERO: NonNullable<PipelineAgenda["contadores"]> = {
  plazo_semana: 0,
  plazo_semana_importe_eur: 0,
  accion_vencida: 0,
  go_no_go: 0,
  sin_paso: 0,
  plazo_pasado: 0,
};

/** El titular, por su texto entero: «Go/No-Go» va en un `span` que no se parte. */
const titular = (texto: string) => screen.getByText((_, nodo) => nodo?.tagName === "P" && nodo.textContent === texto);
const tira = () => screen.queryByRole("list", { name: "Próximos 7 días" });

beforeEach(() => {
  agenda = {
    items: [ITEM, PASADO],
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
      ...A_CERO,
      plazo_semana: 1,
      plazo_semana_importe_eur: 940_000,
      go_no_go: 2,
      sin_paso: 2,
      plazo_pasado: 5,
    },
  };
});

describe("TuDia", () => {
  it("cuenta lo que todavía se puede hacer, cada compromiso en su día, y lleva a cerrar lo que ya pasó", () => {
    render(<TuDia />);

    expect(screen.getByText(/1 oferta por presentar en 7 días \(940 mil € en juego\)/)).toBeInTheDocument();
    expect(titular("2 decisiones Go/No-Go pendientes")).toBeInTheDocument();
    expect(screen.getByText("2 oportunidades sin próxima acción")).toBeInTheDocument();

    const dias = within(tira()!).getAllByRole("listitem");
    expect(dias).toHaveLength(8);
    expect(dias.filter((dia) => /: 1 compromiso$/.test(dia.textContent ?? ""))).toHaveLength(1);

    expect(screen.getByText(/5 oportunidades siguen abiertas y ya no admiten oferta/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cerrarlas en la agenda" })).toHaveAttribute(
      "href",
      "/mi-pipeline?filtro=plazo_pasado",
    );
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
    agenda.contadores = { ...A_CERO, accion_vencida: 3, sin_paso: 1 };
    render(<TuDia />);

    expect(screen.getByText("3 acciones de hoy o vencidas").closest("a")).toBeNull();
    expect(screen.getByRole("link", { name: "Ver las acciones" })).toHaveAttribute(
      "href",
      "/mi-pipeline?filtro=accion_vencida",
    );
  });

  it("una oferta sin importe declarado no dice que hay 0 € en juego", () => {
    agenda.contadores = { ...A_CERO, plazo_semana: 1 };
    render(<TuDia />);

    expect(screen.getByText("1 oferta por presentar en 7 días")).toBeInTheDocument();
    expect(screen.queryByText(/0\s*€/)).toBeNull();
  });

  it("lo que está a cero no se escribe en la línea de la semana", () => {
    agenda.contadores = { ...A_CERO, accion_vencida: 1 };
    render(<TuDia />);

    expect(screen.getByText("1 acción de hoy o vencida")).toBeInTheDocument();
    expect(screen.queryByText(/por presentar/)).toBeNull();
  });

  it("la semana abre plegada y se despliega bajo demanda, sin el plazo pasado", () => {
    render(<TuDia />);

    const boton = screen.getByRole("button", { name: /Ver la semana · 1/ });
    expect(boton).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: /Mantenimiento S\/4/ })).toBeNull();

    fireEvent.click(boton);
    expect(screen.getByRole("button", { name: "Ocultar la semana" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: /Mantenimiento S\/4/ })).toBeInTheDocument();
    expect(screen.queryByText("Soporte Basis del SMS")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Vencido" })).toBeNull();
  });

  it("con una API que aún no manda la franja, enseña los contadores de siempre", () => {
    agenda.contadores = undefined;
    render(<TuDia />);

    expect(screen.getByText(/6 ofertas por presentar en 7 días/)).toBeInTheDocument();
    expect(titular("7 decisiones Go/No-Go pendientes")).toBeInTheDocument();
  });

  it("sin nada pendiente es una frase, sin cifras a cero, tira de días ni aviso de plazos pasados", () => {
    Object.assign(agenda, { items: [], contadores: A_CERO });
    render(<TuDia />);

    expect(screen.getByText("Nada pendiente esta semana.")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/Go\/No-Go pendiente/);
    expect(tira()).not.toBeInTheDocument();
    expect(screen.queryByText(/ya no admite/)).toBeNull();
    expect(screen.getByRole("link", { name: /Buscar oportunidades en el Radar/ })).toHaveAttribute("href", "/radar");
  });

  it("con la lista recortada no dice que no hay nada: avisa de que faltan", () => {
    Object.assign(agenda, { items: [], contadores: A_CERO, pursuits_truncados: true });
    render(<TuDia />);

    expect(screen.queryByText("Nada pendiente esta semana.")).not.toBeInTheDocument();
    expect(screen.getByText(/Hay más compromisos de los que caben en la lista/)).toBeInTheDocument();
    expect(screen.queryByText(/ya no admite/)).toBeNull();
  });

  it("con solo un plazo pasado no dice que no hay nada: avisa de cerrarlo, en singular", () => {
    Object.assign(agenda, { items: [PASADO], contadores: { ...A_CERO, plazo_pasado: 1 } });
    render(<TuDia />);

    expect(screen.queryByText("Nada pendiente esta semana.")).not.toBeInTheDocument();
    expect(screen.getByText("1 oportunidad sigue abierta y ya no admite oferta.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cerrarla en la agenda" })).toBeInTheDocument();
  });

  it("un plazo del pliego calculado lo dice y nombra su licitación; sin fecha ni sale ni se cuenta", () => {
    const hito: NonNullable<PipelineAgendaItem["hito"]> = {
      clave: "consultas-1",
      tipo: "consultas",
      nombre: "Fin de consultas",
      texto: "Hasta 6 días antes",
      origen_fecha: "calculada",
      explicacion: "Calculada: 6 días naturales antes.",
      cita: null,
      expediente_pliego: "EXP-1",
    };
    const consultas: PipelineAgendaItem = { ...ITEM, kind: "hito", due_kind: "hito_pliego", hito };
    const muestras = { ...hito, clave: "muestras-1", nombre: "Muestras", origen_fecha: null };
    agenda.items = [consultas, { ...consultas, urgencia: "sin_fecha", dias_restantes: null, hito: muestras }];
    render(<TuDia />);
    fireEvent.click(screen.getByRole("button", { name: "Ver la semana · 1" }));

    const tarjeta = within(screen.getByRole("link", { name: /Fin de consultas/ }));
    expect(tarjeta.getByText("Calculada")).toBeInTheDocument();
    expect(tarjeta.getByText("Mantenimiento S/4")).toBeInTheDocument();
  });
});
