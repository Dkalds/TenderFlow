import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { PursuitActivity } from "@/components/pursuits/pursuit-activity";
import type { PursuitDetail } from "@/lib/api-types";

type Evento = NonNullable<PursuitDetail["events"]>[number];

function evento(overrides: Partial<Evento> = {}): Evento {
  return {
    id: 1,
    pursuit_id: 10,
    event_type: "pursuit.created",
    actor_user_id: 3,
    payload: {},
    created_at: "2026-07-30T10:00:00Z",
    ...overrides,
  } as Evento;
}

describe("PursuitActivity", () => {
  it("declara el vacío en vez de dejar el panel mudo", () => {
    render(<PursuitActivity events={[]} />);
    expect(screen.getByText(/Sin actividad registrada/)).toBeInTheDocument();
  });

  it("traduce el tipo de evento y nombra al actor", () => {
    render(<PursuitActivity events={[evento()]} />);
    expect(screen.getByText("Oportunidad abierta")).toBeInTheDocument();
    expect(screen.getByText(/Usuario #3/)).toBeInTheDocument();
  });

  it("sube el cambio de fase al titular, con el nombre de la fase", () => {
    render(
      <PursuitActivity
        events={[
          evento({
            id: 2,
            event_type: "pursuit.updated",
            payload: {
              changes: { status: { from: "identified", to: "qualifying" } },
              from_version: 1,
              to_version: 2,
            },
          }),
        ]}
      />,
    );
    expect(screen.getByText("Pasa a «En cualificación»")).toBeInTheDocument();
    // El estado ya está en el titular: no se repite debajo.
    expect(screen.queryByText("Estado:")).not.toBeInTheDocument();
    expect(screen.queryByText("qualifying")).not.toBeInTheDocument();
  });

  it("pinta los demás cambios como campo, antes y después, en vocabulario de pantalla", () => {
    render(
      <PursuitActivity
        events={[
          evento({
            id: 2,
            event_type: "pursuit.updated",
            payload: {
              changes: {
                decision: { from: "pending", to: "go" },
                offer_price_eur: { from: null, to: 2_080_000 },
              },
            },
          }),
        ]}
      />,
    );
    expect(screen.getByText("Decisión:")).toBeInTheDocument();
    expect(screen.getByText("GO")).toBeInTheDocument();
    // El mismo nombre que el campo tiene en toda la ficha.
    expect(screen.getByText("Oferta prevista:")).toBeInTheDocument();
    expect(screen.getByText(/2,\d\s?M/)).toBeInTheDocument();
  });

  it("traduce el sello del contraste del pliego y enseña sus conteos", () => {
    render(
      <PursuitActivity
        events={[
          evento({
            id: 5,
            event_type: "checklist_evaluated",
            payload: { cumple: 12, no_cumple: 3, desconocido: 4, licitacion_id: "2026/0410" },
          }),
        ]}
      />,
    );
    expect(screen.getByText("Pliego contrastado con la capacidad")).toBeInTheDocument();
    expect(screen.getByText("12 cumple · 3 no cumple · 4 sin dato")).toBeInTheDocument();
  });

  it("con los conteos nuevos, cuenta solo lo extraído y dice cuándo no se extrajo nada", () => {
    render(
      <PursuitActivity
        events={[
          evento({
            id: 6,
            event_type: "checklist_evaluated",
            payload: { cumple: 2, no_cumple: 0, desconocido: 4, requisitos_extraidos: 3, desconocido_extraidos: 1 },
          }),
          evento({
            id: 7,
            event_type: "checklist_evaluated",
            payload: { cumple: 0, no_cumple: 0, desconocido: 4, requisitos_extraidos: 0, desconocido_extraidos: 0 },
          }),
        ]}
      />,
    );
    expect(screen.getByText("2 cumple · 0 no cumple · 1 sin dato")).toBeInTheDocument();
    expect(screen.getByText("Sin requisitos extraídos del pliego")).toBeInTheDocument();
    expect(screen.queryByText(/4 sin dato/)).not.toBeInTheDocument();
  });

  it("traduce los marcados del kit y nombra el documento", () => {
    const kitNombres = new Map([["deuc_c", "Sección C del DEUC"]]);
    render(
      <PursuitActivity
        kitNombres={kitNombres}
        events={[
          evento({ id: 8, event_type: "kit_item_marcado", payload: { clave: "deuc_c", listo: true } }),
          evento({ id: 9, event_type: "kit_item_marcado", payload: { clave: "deuc_c", listo: false } }),
          evento({ id: 10, event_type: "kit_item_marcado", payload: { clave: "deuc_c", tarea_id: 4 } }),
          evento({ id: 11, event_type: "kit_item_marcado", payload: { clave: "otro", listo: true } }),
        ]}
      />,
    );
    expect(screen.queryByText("kit_item_marcado")).not.toBeInTheDocument();
    expect(screen.getAllByText("Documento del kit listo")).toHaveLength(2);
    expect(screen.getByText("Documento del kit desmarcado")).toBeInTheDocument();
    expect(screen.getByText("Documento del kit asignado")).toBeInTheDocument();
    // Tres con nombre conocido; el cuarto se queda en el titular.
    expect(screen.getAllByText("«Sección C del DEUC»")).toHaveLength(3);
  });

  it("traduce la confirmación de la fila del acta en vez de enseñar el tipo técnico", () => {
    render(
      <PursuitActivity
        events={[
          evento({
            id: 12,
            event_type: "fila_acta_confirmada",
            payload: { lote_numero: "1", licitador_normalizado: "mi empresa sl" },
          }),
        ]}
      />,
    );
    expect(screen.getByText("Empresa confirmada en el acta de la mesa")).toBeInTheDocument();
    expect(screen.queryByText("fila_acta_confirmada")).not.toBeInTheDocument();
  });

  it("cuenta lo que pasa con las obligaciones del contrato ganado", () => {
    const obligacion = (id: number, payload: Record<string, unknown>) =>
      evento({ id, event_type: "obligacion_contrato", payload: { clave: "sla1", ...payload } });
    render(
      <PursuitActivity
        events={[
          obligacion(1, { accion: "vigente", contenido: { titulo: "Disponibilidad" } }),
          obligacion(2, { accion: "revision", cumple: false }),
          obligacion(3, { accion: "revision", cumple: true, corrige: 2 }),
          obligacion(4, { accion: "descartada" }),
          obligacion(5, { accion: "tarea", tarea_id: 9 }),
          obligacion(6, {}),
        ]}
      />,
    );
    expect(screen.queryByText("obligacion_contrato")).not.toBeInTheDocument();
    expect(screen.getByText("Obligación del contrato en seguimiento")).toBeInTheDocument();
    expect(screen.getByText("«Disponibilidad»")).toBeInTheDocument();
    expect(screen.getByText("Obligación revisada: no cumple")).toBeInTheDocument();
    expect(screen.getByText("Revisión corregida: cumple")).toBeInTheDocument();
    expect(screen.getByText("Obligación del contrato descartada")).toBeInTheDocument();
    expect(screen.getByText("Fecha puesta a la próxima revisión de una obligación")).toBeInTheDocument();
    expect(screen.getByText("Obligación del contrato actualizada")).toBeInTheDocument();
  });

  it("cuenta qué le pasó a cada pregunta al órgano, con su texto si viaja", () => {
    const pregunta = (id: number, payload: Record<string, unknown>) =>
      evento({ id, event_type: "pregunta_organo", payload: { clave: "m:1", ...payload } });
    render(
      <PursuitActivity
        events={[
          pregunta(1, { texto: "¿Hay visita?", estado: "borrador" }),
          pregunta(2, { texto: "¿Se puede visitar la sede?" }),
          pregunta(3, { estado: "enviada", enviada_el: "2027-01-05" }),
          pregunta(4, { estado: "respondida", respuesta: "Sí" }),
          pregunta(5, { estado: "respondida", respuesta: "Sí, el lunes", correccion: true }),
        ]}
      />,
    );
    expect(screen.getAllByRole("listitem").map((li) => li.querySelector("p")?.textContent)).toEqual([
      "Pregunta al órgano corregida",
      "Respuesta del órgano registrada",
      "Pregunta al órgano marcada como enviada",
      "Pregunta al órgano corregida",
      "Pregunta al órgano en borrador",
    ]);
    expect(screen.getByText("«¿Se puede visitar la sede?»")).toBeInTheDocument();
    expect(screen.queryByText("pregunta_organo")).not.toBeInTheDocument();
  });

  it("nombra al actor cuando conoce al miembro", () => {
    render(
      <PursuitActivity
        events={[evento()]}
        miembros={[{ user_id: 3, display_name: "Guillermo Bentabol", email: null }]}
      />,
    );
    expect(screen.getByText(/Guillermo Bentabol/)).toBeInTheDocument();
  });

  it("ordena de más reciente a más antiguo", () => {
    render(
      <PursuitActivity
        events={[
          evento({ id: 1, event_type: "pursuit.created" }),
          evento({ id: 2, event_type: "pursuit.updated" }),
        ]}
      />,
    );
    const entradas = screen.getAllByRole("listitem");
    expect(entradas[0]).toHaveTextContent("Actualización");
  });

  it("no revienta con un payload que no tiene la forma esperada", () => {
    render(
      <PursuitActivity
        events={[
          evento({ id: 3, event_type: "pursuit.updated", payload: { changes: "no es un objeto" } }),
          evento({ id: 4, event_type: "tipo.desconocido", payload: {} }),
        ]}
      />,
    );
    // El evento desconocido se pinta con su tipo crudo, no se descarta.
    expect(screen.getByText("tipo.desconocido")).toBeInTheDocument();
  });
});
