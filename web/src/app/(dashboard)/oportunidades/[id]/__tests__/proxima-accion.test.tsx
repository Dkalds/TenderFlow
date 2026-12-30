/**
 * La próxima acción de la ficha: con tareas abiertas es la primera de ellas, y
 * sin ellas el texto escrito a mano. Hooks reales sobre `fetch` doblado, que es
 * donde se ve a qué ruta va cada escritura.
 */
import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { PursuitTask } from "@/hooks/use-pursuit-tasks";
import type { Pursuit } from "@/hooks/use-pursuits";
import { useOrganizationStore } from "@/lib/organization-store";
import { toast } from "@/lib/toast";
import { diaISO } from "@/lib/utils";
import { conProveedores } from "@/test/proveedores";
import { escrituras, respuesta, servir } from "@/test/respuesta-api";
import { oportunidad } from "../../__tests__/oportunidad";
import { DecisionComite } from "../_components/decision-comite";
import { FichaCabecera } from "../_components/ficha-cabecera";
import { ProximaAccion } from "../_components/proxima-accion";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("../_components/acciones-cabecera", () => ({ AccionesCabecera: () => null }));
vi.mock("@/components/etiquetas/etiquetas-objeto", () => ({ EtiquetasEditor: () => null }));

const ORGANIZACIONES = [{ id: 7, is_personal: false, name: "Equipo", role: "owner", created_at: "2026-09-01T10:00Z" }];

const tarea = (cambios: Partial<PursuitTask>) =>
  ({
    id: 31,
    titulo: "Pedir el DEUC",
    estado: "pendiente",
    vence: null,
    responsable_name: "Ana Gómez",
    dependencias: [],
    ...cambios,
  }) as PursuitTask;

/** Lo que hace la ficha: decide si se edita y vuelve a montar la decisión con cada versión. */
function Ficha({ pursuit }: { pursuit: Pursuit }) {
  const [editando, setEditando] = React.useState(false);
  return (
    <>
      <ProximaAccion pursuit={pursuit} editando={editando} onEditar={setEditando} />
      <DecisionComite key={pursuit.version} pursuit={pursuit} />
    </>
  );
}

function montar(pursuit: Pursuit, tareas: PursuitTask[] | Response) {
  const fetchMock = servir(
    (url, metodo) => (metodo === "GET" && url.includes("/tasks") ? tareas : { ...pursuit, version: 5 }),
    ORGANIZACIONES,
  );
  const vista = render(<Ficha pursuit={pursuit} />, { wrapper: conProveedores() });
  return { ...vista, fetchMock };
}

const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  useOrganizationStore.setState({ activeOrganizationId: 7 });
});

describe("ProximaAccion — sin tareas", () => {
  it("guarda el texto a mano con la versión que se veía, avisa y se cierra", async () => {
    const { fetchMock } = montar(oportunidad(), []);
    pulsar("Añadir");
    const campo = await screen.findByLabelText("Qué toca hacer");
    expect(campo).toHaveFocus();
    fireEvent.change(campo, { target: { value: " Llamar al órgano " } });
    pulsar("Guardar");

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Próxima acción guardada"));
    expect(screen.queryByLabelText("Qué toca hacer")).not.toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([
      [
        "PATCH",
        "/api/v1/pursuits/9?organization_id=7",
        { next_action: "Llamar al órgano", next_action_due: null, expected_version: 4 },
      ],
    ]);
  });

  it("guardar otro bloque de la ficha no borra lo que se está escribiendo", async () => {
    const { rerender } = montar(oportunidad(), []);
    pulsar("Añadir");
    fireEvent.change(await screen.findByLabelText("Qué toca hacer"), { target: { value: "Llamar" } });
    rerender(<Ficha pursuit={oportunidad({ version: 5 })} />);
    expect(screen.getByLabelText("Qué toca hacer")).toHaveValue("Llamar");
  });

  it("Escape la cierra sin guardar", async () => {
    const { fetchMock } = montar(oportunidad(), []);
    pulsar("Añadir");
    fireEvent.keyDown(await screen.findByLabelText("Qué toca hacer"), { key: "Escape" });
    expect(screen.queryByLabelText("Qué toca hacer")).not.toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([]);
  });

  it("si las tareas no llegan no deja escribir encima: ofrece reintentar", async () => {
    montar(oportunidad({ next_action: "Pedir el DEUC" }), respuesta(500, { detail: "caída" }));
    pulsar("Editar");
    expect(await screen.findByText("No se pudieron cargar las tareas")).toBeInTheDocument();
    expect(screen.queryByLabelText("Qué toca hacer")).not.toBeInTheDocument();
    pulsar("Cancelar");
    expect(screen.getByText("Pedir el DEUC")).toBeInTheDocument();
  });

  it("cerrada y sin acción, no reclama una", () => {
    montar(oportunidad({ status: "won", decision: "go" }), []);
    expect(screen.queryByText("Próxima acción")).not.toBeInTheDocument();
  });
});

describe("ProximaAccion — la primera tarea abierta", () => {
  const CON_TAREA = oportunidad({ next_action: "Pedir el DEUC" });

  it("editarla cambia la tarea, no el texto de la oportunidad", async () => {
    const { fetchMock } = montar(CON_TAREA, [tarea({ id: 30, estado: "hecha" }), tarea({ vence: "2026-10-01" })]);
    pulsar("Editar");
    const campo = await screen.findByLabelText("Qué toca hacer");
    fireEvent.change(campo, { target: { value: " " } });
    expect(screen.getByRole("button", { name: "Guardar" })).toBeDisabled();
    fireEvent.change(campo, { target: { value: "Pedir el DEUC firmado" } });
    fireEvent.change(screen.getByLabelText("Cuándo vence"), { target: { value: "" } });
    pulsar("Guardar");

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Próxima acción guardada"));
    expect(escrituras(fetchMock)).toEqual([
      [
        "PATCH",
        "/api/v1/pursuits/9/tasks/31?organization_id=7",
        { titulo: "Pedir el DEUC firmado", vence: null, limpiar_vence: true, limpiar_responsable: false },
      ],
    ]);
  });

  it("solo manda lo que se cambió: la fecha que otra persona haya puesto entretanto se queda", async () => {
    const { fetchMock } = montar(CON_TAREA, [tarea({ vence: "2026-10-01" })]);
    pulsar("Editar");
    fireEvent.change(await screen.findByLabelText("Qué toca hacer"), { target: { value: "Pedir el DEUC firmado" } });
    pulsar("Guardar");
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(escrituras(fetchMock)[0][2]).toEqual({
      titulo: "Pedir el DEUC firmado",
      limpiar_vence: false,
      limpiar_responsable: false,
    });
  });

  it("se completa desde aquí, y se puede deshacer", async () => {
    const { fetchMock } = montar(CON_TAREA, [tarea({ estado: "en_curso" })]);
    fireEvent.click(await screen.findByRole("button", { name: "Completar" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Tarea completada", expect.anything()));

    const opciones: unknown = vi.mocked(toast.success).mock.lastCall?.[1];
    (opciones as { action: { onClick: () => void } }).action.onClick();
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(2));
    // Vuelve al estado que tenía, no a «pendiente».
    expect(escrituras(fetchMock).map(([, , cuerpo]) => (cuerpo as PursuitTask).estado)).toEqual(["hecha", "en_curso"]);
  });

  it("si espera a otra tarea lo dice, y no ofrece completarla", async () => {
    montar(CON_TAREA, [tarea({ dependencias: [32] }), tarea({ id: 32, titulo: "Firmar el DEUC" })]);
    expect(await screen.findByText("Espera a: Firmar el DEUC")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Completar" })).not.toBeInTheDocument();
  });
});

it("la decisión avisa aunque guardar cambie la versión y vuelva a montar el bloque", async () => {
  const pursuit = oportunidad({ status: "go_no_go" });
  montar(pursuit, []);
  pulsar("GO");
  fireEvent.change(screen.getByLabelText("Motivo de la decisión"), { target: { value: "Encaja" } });
  pulsar("Guardar decisión");
  await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Decisión guardada"));
});

describe("FichaCabecera — lo que se consulta en el móvil", () => {
  const cabecera = async (cambios: Partial<Pursuit>, tareas: PursuitTask[] = []) => {
    servir((url) => (url.includes("/tasks") ? tareas : {}), ORGANIZACIONES);
    render(
      <FichaCabecera
        pursuit={oportunidad(cambios)}
        objetoId="9"
        etiquetas={undefined}
        tab="resumen"
        onTab={() => undefined}
        onCompletar={() => undefined}
        onEntrega={() => undefined}
      />,
      { wrapper: conProveedores() },
    );
    const nav = screen.getByRole("navigation", { name: "Acciones rápidas de la oportunidad" });
    return { nav, atajos: () => [...nav.querySelectorAll("button")].map((boton) => boton.textContent) };
  };

  it.each<[string, Partial<Pursuit>, string[]]>([
    ["sin decidir y sin responsable", { status: "qualifying" }, ["GO / NO-GO", "Asignar responsable"]],
    ["en preparación, la entrega", { status: "preparing", decision: "go", responsible_user_id: 5 }, ["Entrega"]],
    ["cerrada, ninguno", { status: "lost", decision: "go" }, []],
  ])("los atajos son los de la fase: %s", async (_caso, cambios, esperados) => {
    const { atajos } = await cabecera(cambios);
    expect(atajos()).toEqual(esperados);
  });

  it("enseña la próxima acción y cuándo toca", async () => {
    await cabecera({ status: "preparing", decision: "go", responsible_user_id: 5 }, [tarea({ vence: diaISO() })]);
    const accion = await screen.findByRole("button", { name: /Próxima acción: ?Pedir el DEUC/ });
    expect(accion).toHaveTextContent("hoy");
  });

  it("presentada, dice cuándo se presentó y no que el plazo venció", async () => {
    const { nav } = await cabecera({
      status: "submitted",
      decision: "go",
      tender_deadline: "2024-05-02T12:00:00Z",
      submitted_at: "2024-05-01T10:00:00Z",
    });
    expect(nav).toHaveTextContent(/Presentada el .*2024/);
    expect(nav).not.toHaveTextContent(/Venc/);
  });
});
