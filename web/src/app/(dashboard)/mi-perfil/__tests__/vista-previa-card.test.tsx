import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { ScoringPreview, ScoringPreviewItem } from "@/lib/api-types";
import { VistaPreviaCard } from "../_components/vista-previa-card";

/** «¿Qué cambia si muevo esto?»: el salto se lee sin cuentas y ningún estado intermedio pasa por respuesta. */

const item = (titulo: string, posicion: number, posicion_actual: number): ScoringPreviewItem => ({
  id_externo: titulo,
  titulo,
  organo_contratacion: "Ayuntamiento de Vigo",
  importe: 120_000,
  fecha_limite: "2026-11-01",
  score: 80,
  band: "Caliente",
  posicion,
  score_actual: 80,
  posicion_actual,
});

const PREVIA: ScoringPreview = {
  total_scored: 42,
  afinidad_origen: "perfil",
  opportunities: [item("Sube", 1, 3), item("Igual", 2, 2), item("Baja", 3, 1), item("Entra", 4, 12)],
  salen: [item("La que sale", 9, 4)],
};

function renderCard(props: Partial<React.ComponentProps<typeof VistaPreviaCard>> = {}) {
  return render(
    <VistaPreviaCard
      previa={PREVIA}
      cargando={false}
      desfasada={false}
      error={null}
      onRetry={vi.fn()}
      conCambios
      {...props}
    />,
  );
}

const fila = (titulo: string) => screen.getByText(titulo).closest("li") as HTMLElement;

describe("VistaPreviaCard", () => {
  it("dice con palabras cuánto se mueve cada una, quién sale y sobre cuántas se ha calculado", () => {
    renderCard();

    expect(within(fila("Sube")).getByText("sube 2 puestos")).toBeInTheDocument();
    expect(within(fila("Baja")).getByText("baja 2 puestos")).toBeInTheDocument();
    // La que no se mueve no lleva coletilla: «igual» diez veces es ruido.
    expect(within(fila("Igual")).queryByText(/sube|baja|entra/)).not.toBeInTheDocument();
    // Venía de fuera de las que se enseñan: no «sube 8», entra.
    expect(within(fila("Entra")).getByText("entra, estaba la 12.ª")).toBeInTheDocument();

    expect(screen.getByText("Deja de estar entre las primeras")).toBeInTheDocument();
    expect(fila("La que sale")).toHaveTextContent("de la 4.ª a la 9.ª");
    expect(screen.getByText(/Las 4 primeras de 42 abiertas en tu ámbito/)).toBeInTheDocument();
  });

  it("un salto de un puesto va en singular", () => {
    renderCard({ previa: { ...PREVIA, opportunities: [item("Una", 1, 2), item("Otra", 2, 1)], salen: [] } });

    expect(within(fila("Una")).getByText("sube 1 puesto")).toBeInTheDocument();
    expect(within(fila("Otra")).getByText("baja 1 puesto")).toBeInTheDocument();
  });

  it.each([
    ["no hay con qué compararla", "ninguno", /la afinidad no cuenta/],
    ["sale de lo que declaró la organización", "organizacion", /se mide contra lo que tu organización declaró/],
  ] as const)("avisa de que la afinidad %s", (_caso, afinidad_origen, aviso) => {
    renderCard({ previa: { ...PREVIA, afinidad_origen } });
    expect(screen.getByText(aviso)).toBeInTheDocument();
  });

  it("mientras llega la primera respuesta no enseña ni lista ni error", () => {
    renderCard({ previa: undefined, cargando: true });

    expect(screen.getByRole("status", { name: "Calculando la vista previa" })).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("un fallo se dice y se puede reintentar", () => {
    const onRetry = vi.fn();
    renderCard({ previa: undefined, error: new Error("500"), onRetry });

    expect(screen.getByText("No se pudo calcular la vista previa")).toBeInTheDocument();
    screen.getByRole("button", { name: "Reintentar" }).click();
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("sin oportunidades abiertas lo dice en vez de enseñar una lista vacía", () => {
    renderCard({ previa: { total_scored: 0, afinidad_origen: "ninguno", opportunities: [], salen: [] } });
    expect(screen.getByText("No hay oportunidades abiertas en tu ámbito")).toBeInTheDocument();
  });

  it("con unos pesos que no se pueden guardar no enseña una vista previa vieja", () => {
    renderCard({ disponible: false });

    expect(screen.getByText(/tal como están no se pueden guardar/)).toBeInTheDocument();
    expect(screen.queryByText("Sube")).not.toBeInTheDocument();
  });

  it("marca la lista como desfasada mientras llega la nueva, sin cambiarla por un esqueleto", () => {
    const { container } = renderCard({ desfasada: true });

    expect(container.querySelector("[aria-busy='true']")).not.toBeNull();
    expect(screen.getByText("Sube")).toBeInTheDocument();
  });

  it("sin cambios pendientes habla del perfil de ahora, no de una prueba", () => {
    renderCard({ conCambios: false });

    expect(screen.getByText("con tu perfil de ahora")).toBeInTheDocument();
    expect(screen.queryByText(/comparadas con el orden que tienen hoy/)).not.toBeInTheDocument();
  });
});
