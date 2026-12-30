import type { ComponentProps } from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { PursuitActivity } from "@/components/pursuits/pursuit-activity";

type Props = ComponentProps<typeof PursuitActivity>;

/** Pinta un evento por `[tipo, payload]`, con ids correlativos: el último es el más reciente. */
function pintar(eventos: Array<[tipo: string, payload?: Record<string, unknown>]>, props: Partial<Props> = {}) {
  const events = eventos.map(([event_type, payload = {}], indice) => ({
    id: indice + 1,
    pursuit_id: 10,
    event_type,
    actor_user_id: 3,
    payload,
    created_at: "2026-07-30T10:00:00Z",
  }));
  render(<PursuitActivity events={events as Props["events"]} {...props} />);
}

const titulares = () => screen.getAllByRole("listitem").map((li) => li.querySelector("p")?.textContent);

describe("PursuitActivity", () => {
  it("declara el vacío en vez de dejar el panel mudo", () => {
    pintar([]);
    expect(screen.getByText(/Sin actividad registrada/)).toBeInTheDocument();
  });

  it("traduce el tipo de evento y nombra al actor, por su id si no lo conoce", () => {
    pintar([["pursuit.created"]]);
    expect(screen.getByText("Oportunidad abierta")).toBeInTheDocument();
    expect(screen.getByText(/Usuario #3/)).toBeInTheDocument();
  });

  it("nombra al actor cuando conoce al miembro", () => {
    pintar([["pursuit.created"]], { miembros: [{ user_id: 3, display_name: "Guillermo Bentabol", email: null }] });
    expect(screen.getByText(/Guillermo Bentabol/)).toBeInTheDocument();
  });

  it("sube el cambio de fase al titular, con el nombre de la fase", () => {
    pintar([["pursuit.updated", { changes: { status: { from: "identified", to: "qualifying" } } }]]);
    expect(screen.getByText("Pasa a «En cualificación»")).toBeInTheDocument();
    // El estado ya está en el titular: no se repite debajo.
    expect(screen.queryByText("Estado:")).not.toBeInTheDocument();
    expect(screen.queryByText("qualifying")).not.toBeInTheDocument();
  });

  it("pinta los demás cambios como campo, antes y después, en vocabulario de pantalla", () => {
    const changes = { decision: { from: "pending", to: "go" }, offer_price_eur: { from: null, to: 2_080_000 } };
    pintar([["pursuit.updated", { changes }]]);
    expect(screen.getByText("Decisión:")).toBeInTheDocument();
    expect(screen.getByText("GO")).toBeInTheDocument();
    // El mismo nombre que el campo tiene en toda la ficha.
    expect(screen.getByText("Oferta prevista:")).toBeInTheDocument();
    expect(screen.getByText(/2,\d\s?M/)).toBeInTheDocument();
  });

  it.each([
    ["el sello antiguo, todo", { cumple: 12, no_cumple: 3, desconocido: 4 }, "12 cumple · 3 no cumple · 4 sin dato"],
    [
      "el nuevo, solo lo extraído",
      { cumple: 2, no_cumple: 0, desconocido: 4, requisitos_extraidos: 3, desconocido_extraidos: 1 },
      "2 cumple · 0 no cumple · 1 sin dato",
    ],
    [
      "sin nada extraído, eso",
      { cumple: 0, no_cumple: 0, desconocido: 4, requisitos_extraidos: 0, desconocido_extraidos: 0 },
      "Sin requisitos extraídos del pliego",
    ],
  ])("el contraste del pliego enseña: %s", (_caso, payload, resumen) => {
    pintar([["checklist_evaluated", payload]]);
    expect(screen.getByText("Pliego contrastado con la capacidad")).toBeInTheDocument();
    expect(screen.getByText(resumen)).toBeInTheDocument();
  });

  it("traduce los marcados del kit y nombra el documento", () => {
    pintar(
      [
        ["kit_item_marcado", { clave: "deuc_c", listo: true }],
        ["kit_item_marcado", { clave: "deuc_c", listo: false }],
        ["kit_item_marcado", { clave: "deuc_c", tarea_id: 4 }],
        ["kit_item_marcado", { clave: "otro", listo: true }],
      ],
      { kitNombres: new Map([["deuc_c", "Sección C del DEUC"]]) },
    );
    expect(titulares()).toEqual([
      "Documento del kit listo",
      "Documento del kit asignado",
      "Documento del kit desmarcado",
      "Documento del kit listo",
    ]);
    // Tres con nombre conocido; el cuarto se queda en el titular.
    expect(screen.getAllByText("«Sección C del DEUC»")).toHaveLength(3);
  });

  it("traduce la confirmación de la fila del acta en vez de enseñar el tipo técnico", () => {
    pintar([["fila_acta_confirmada", { lote_numero: "1", licitador_normalizado: "mi empresa sl" }]]);
    expect(titulares()).toEqual(["Empresa confirmada en el acta de la mesa"]);
  });

  it("cuenta lo que pasa con las obligaciones del contrato ganado", () => {
    pintar([
      ["obligacion_contrato", { accion: "vigente", contenido: { titulo: "Disponibilidad" } }],
      ["obligacion_contrato", { accion: "revision", cumple: false }],
      ["obligacion_contrato", { accion: "revision", cumple: true, corrige: 2 }],
      ["obligacion_contrato", { accion: "descartada" }],
      ["obligacion_contrato", { accion: "tarea", tarea_id: 9 }],
      ["obligacion_contrato", {}],
    ]);
    expect(titulares()).toEqual([
      "Obligación del contrato actualizada",
      "Fecha puesta a la próxima revisión de una obligación",
      "Obligación del contrato descartada",
      "Revisión corregida: cumple",
      "Obligación revisada: no cumple",
      "Obligación del contrato en seguimiento",
    ]);
    expect(screen.getByText("«Disponibilidad»")).toBeInTheDocument();
  });

  it("cuenta qué le pasó a cada pregunta al órgano, con su texto si viaja", () => {
    pintar([
      ["pregunta_organo", { texto: "¿Hay visita?", estado: "borrador" }],
      ["pregunta_organo", { texto: "¿Se puede visitar la sede?" }],
      ["pregunta_organo", { estado: "enviada", enviada_el: "2027-01-05" }],
      ["pregunta_organo", { estado: "respondida", respuesta: "Sí" }],
      ["pregunta_organo", { estado: "respondida", respuesta: "Sí, el lunes", correccion: true }],
    ]);
    expect(titulares()).toEqual([
      "Pregunta al órgano corregida",
      "Respuesta del órgano registrada",
      "Pregunta al órgano marcada como enviada",
      "Pregunta al órgano corregida",
      "Pregunta al órgano en borrador",
    ]);
    expect(screen.getByText("«¿Se puede visitar la sede?»")).toBeInTheDocument();
  });

  it("un payload sin la forma esperada no rompe y un evento desconocido sale con su tipo crudo", () => {
    pintar([["pursuit.updated", { changes: "no es un objeto" }], ["tipo.desconocido"]]);
    expect(titulares()).toEqual(["tipo.desconocido", "Actualización"]);
  });
});
