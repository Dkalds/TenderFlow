/** Resumen: dónde está la oportunidad, qué la mueve, con qué se decide y qué falta. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { diaISO } from "@/lib/utils";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { escrituras, respuesta } from "@/test/respuesta-api";
import { FasesEnVertical } from "../_components/dibujo-fases";
import { boyaDe, DIQUE_FICHA, frenteDe } from "../_lib/fases-ficha";

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useParams: () => ({ id: "9" }),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import {
  CONTROL,
  DESCARGA,
  FICHA,
  KIT,
  LICITACION,
  matriz,
  montarFicha,
  pulsar,
  tarea,
  TEST_LENTO,
} from "./montar-ficha";

const PATCH = "/api/v1/pursuits/9?organization_id=7";
const PREPARANDO = { status: "preparing", decision: "go", decision_reason: "Encaja" } as const;
const KIT_COMPLETO = { ...KIT, items: KIT.items.map((item) => ({ ...item, listo: true })) };
const escribir = (rotulo: string, value: string) =>
  fireEvent.change(screen.getByLabelText(rotulo), { target: { value } });
/** Los botones que llegan con su popover están antes, pero desactivados. */
const activo = async (name: string) => {
  await waitFor(() => expect(screen.getByRole("button", { name })).toBeEnabled(), DESCARGA);
  fireEvent.click(screen.getByRole("button", { name }));
};

describe("el límite de lotes del anuncio", TEST_LENTO, () => {
  it.each([
    [{ max_oferta: 2, max_adjudicacion: 1 }, "el anuncio solo deja presentarse a 2."],
    [{ max_oferta: 5, max_adjudicacion: 1 }, "el anuncio deja ganar 1 como mucho."],
    [{ max_adjudicacion: 1 }, "el anuncio deja ganar 1 como mucho."],
  ])("con %j avisa de que hay abiertos más lotes", async (limites, tope) => {
    montarFicha({ pursuit: { lote_numero: "1", limite_lotes: { abiertas: 3, ...limites } } });
    expect(await screen.findByRole("note", undefined, DESCARGA)).toHaveTextContent(
      `Tienes oportunidades abiertas para 3 lotes de este expediente y ${tope}`,
    );
  });
});

describe("las fases", TEST_LENTO, () => {
  it("marca la actual y dice de cuándo es cada una", async () => {
    montarFicha({ pursuit: { ...PREPARANDO, decision_at: "2026-10-02T10:00:00Z" } });
    const fases = within(await screen.findByRole("navigation", { name: "Fase de la oportunidad" }, DESCARGA));
    await waitFor(() =>
      expect(fases.getAllByRole("listitem").map((li) => li.textContent?.replaceAll("\u00a0", " "))).toEqual([
        "Identificada (hecha)23 sept",
        "En cualificación (hecha)",
        "Decisión (hecha)Go, 2 oct",
        "Preparando oferta1 de 2 listos",
        "Presentada",
        "Resultado",
      ]),
    );
    expect(fases.getByText("Preparando oferta").closest("li")).toHaveAttribute("aria-current", "step");
  });

  it.each(["won", "lost"] as const)("cerrada como «%s», la última nombra el resultado", async (status) => {
    montarFicha({ pursuit: { status, decision: "go", outcome: status } });
    const fases = await screen.findByRole("navigation", { name: "Fase de la oportunidad" }, DESCARGA);
    expect(within(fases).getAllByRole("listitem").at(-1)).toHaveTextContent(status === "won" ? "Ganada" : "Perdida");
    // Solo la ganada sigue en alguna parte: su contrato.
    const enlace = screen.queryByRole("link", { name: "Ver el contrato" });
    if (status === "won") expect(enlace).toHaveAttribute("href", "/oportunidades?vista=cartera&obligaciones=9");
    else expect(enlace).toBeNull();
  });

  it("retirada sin decidir, el agua se queda en la última fase que pisó y no se pide puntuar", async () => {
    montarFicha({
      pursuit: { status: "withdrawn", outcome: "cancelled" },
      api: { [`GET ${FICHA}/go-no-go`]: matriz() },
    });
    const decidido = within(await screen.findByRole("region", { name: "Con qué se decidió" }, DESCARGA));
    expect(decidido.getByText("Se cerró sin decidir Go o No-Go.")).toBeInTheDocument();
    expect(await decidido.findByText("No se puntuó ningún criterio.")).toBeInTheDocument();
    expect(decidido.queryByRole("list", { name: "Criterios" })).toBeNull();
    const fases = within(screen.getByRole("navigation", { name: "Fase de la oportunidad" })).getAllByRole("listitem");
    expect(fases.map((li) => /\(hecha\)/.test(li.textContent ?? ""))).toEqual([
      true,
      false,
      false,
      false,
      false,
      false,
    ]);
    expect(fases.at(-1)).toHaveAttribute("aria-current", "step");
  });
});

describe("el río de las fases", () => {
  const pursuit = (cambios: Partial<Pursuit>) =>
    ({ decision: "pending", events: [], ...cambios }) as unknown as Pursuit;

  it("en una retirada el agua llega hasta donde llegó la oportunidad", () => {
    const frente = (cambios: Partial<Pursuit>) => frenteDe(pursuit({ status: "withdrawn", ...cambios }));
    expect(frente({})).toBe(frenteDe(pursuit({ status: "identified" })));
    expect(frente({ decision: "no_go" })).toBe(DIQUE_FICHA);
    expect(frente({ decision: "go", submitted_at: "2026-10-05T10:00:00Z" })).toBe(
      frenteDe(pursuit({ status: "submitted" })),
    );
  });

  it.each([
    [{}, 1],
    [{ decision: "no_go" }, 3],
    [{ decision: "go", submitted_at: "2026-10-05T10:00:00Z" }, 5],
  ] as const)("y en móvil también: %o moja %i", (cambios, mojadas) => {
    const { container } = render(<FasesEnVertical pursuit={pursuit({ status: "withdrawn", ...cambios })} />, {
      wrapper: conProveedores(crearQueryClientDePrueba()),
    });
    const conAgua = [...container.querySelectorAll("li")].map((fila) => fila.querySelector(".fill-rio-1") != null);
    expect(conAgua).toEqual([0, 1, 2, 3, 4, 5].map((i) => i < mojadas));
  });

  it("la boya de una cerrada está sobre su rótulo, el último", () => {
    expect(boyaDe("withdrawn")).toBe(boyaDe("won"));
    expect(boyaDe("go_no_go")).toBeLessThan(DIQUE_FICHA);
  });
});

// CU-05 CU-06
describe("lo que mueve la oportunidad", TEST_LENTO, () => {
  it("Go pide el motivo y la lleva a preparar la oferta", async () => {
    const { fetchMock } = montarFicha({ pursuit: { status: "go_no_go" } });
    await activo("Go");
    // Con el botón apagado, qué falta.
    expect(screen.getByText(/^Escribe el motivo para guardar\./)).toBeInTheDocument();
    escribir("Motivo de la decisión", "Encaja");
    expect(screen.getByText("Pasa a «Preparando oferta».")).toBeInTheDocument();
    await pulsar("Guardar decisión");
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Decisión guardada"));
    // «Go» y «No-Go» se van con la decisión: el foco se queda en las acciones de la ficha.
    await waitFor(() => expect(document.activeElement?.closest("#ficha-acciones")).not.toBeNull());
    expect(escrituras(fetchMock)).toContainEqual([
      "PATCH",
      PATCH,
      { status: "preparing", decision: "go", decision_reason: "Encaja", expected_version: 4 },
    ]);
  });

  it("No-Go pide la causa y la retira; «Otro» exige escribirla", async () => {
    const { fetchMock } = montarFicha({ pursuit: { status: "go_no_go" } });
    await activo("No-Go");
    await pulsar("Otro");
    expect(screen.getByRole("button", { name: "Guardar decisión" })).toBeDisabled();
    escribir("Motivo de la decisión", "Fuera de perímetro");
    await pulsar("Guardar decisión");
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Decisión guardada"));
    expect(escrituras(fetchMock).at(-1)?.[2]).toEqual({
      status: "withdrawn",
      outcome: "cancelled",
      outcome_reason_code: "otro",
      decision: "no_go",
      decision_reason: "Fuera de perímetro",
      expected_version: 4,
    });
  });

  it("antes de «Decisión» se avanza un paso o se decide ya", async () => {
    const { fetchMock } = montarFicha();
    await waitFor(() => expect(screen.getByRole("button", { name: "Decidir ya" })).toBeEnabled(), DESCARGA);
    await pulsar("Empezar a cualificar");
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Pasa a En cualificación"));
    expect(escrituras(fetchMock)).toContainEqual(["PATCH", PATCH, { status: "qualifying", expected_version: 4 }]);
  });

  it("mientras avanza, el botón no se repite ni suelta el foco, y sigue con el paso siguiente", async () => {
    let contestar: (pursuit: Pursuit) => void = () => {};
    const { fetchMock, servidor } = montarFicha({
      api: { [`PATCH ${FICHA}`]: () => new Promise<Pursuit>((resolve) => (contestar = resolve)) },
    });
    const boton = await screen.findByRole("button", { name: "Empezar a cualificar" }, DESCARGA);
    boton.focus();
    fireEvent.click(boton);
    // `aria-disabled` y no `disabled`: con él un navegador suelta el foco, y este DOM no lo enseña.
    await waitFor(() => expect(boton).toHaveAttribute("aria-disabled", "true"));
    expect(boton).toBeEnabled();
    fireEvent.click(boton);
    expect(escrituras(fetchMock).filter(([metodo]) => metodo === "PATCH")).toHaveLength(1);

    servidor.pursuit = { ...servidor.pursuit, status: "qualifying", version: 5 };
    contestar(servidor.pursuit);
    await waitFor(() => expect(boton).not.toHaveAttribute("aria-disabled"));
    expect(screen.getByRole("button", { name: "Llevar a decisión" })).toHaveFocus();
  });

  it("llevada a decisión, el botón pulsado ya no está y el foco sigue en las acciones", async () => {
    montarFicha({ pursuit: { status: "qualifying" } });
    await pulsar("Llevar a decisión");
    expect(await screen.findByRole("button", { name: "No-Go" })).toBeInTheDocument();
    await waitFor(() => expect(document.activeElement?.closest("#ficha-acciones")).not.toBeNull());
  });

  it("registrado el resultado, el foco pasa a lo que toca después", async () => {
    montarFicha({ pursuit: { status: "submitted", decision: "go" } });
    await pulsar("Registrar resultado");
    const dialogo = within(await screen.findByRole("dialog", {}, DESCARGA));
    fireEvent.click(dialogo.getByRole("button", { name: "Ganada" }));
    fireEvent.change(dialogo.getByLabelText("Importe adjudicado (€)"), { target: { value: "170000" } });
    fireEvent.click(dialogo.getByRole("button", { name: "Confirmar cierre" }));
    await waitFor(() => expect(screen.getByRole("link", { name: "Ver el contrato" })).toHaveFocus());
  });

  it("marcar presentada pregunta antes de mandar nada, y manda la fecha con la fase", async () => {
    const { fetchMock } = montarFicha({
      pursuit: PREPARANDO,
      api: { [`GET ${FICHA}/kit/control`]: { ...CONTROL, bloqueos: ["Falta precio"] } },
    });
    await pulsar("Marcar presentada");
    const dialogo = within(await screen.findByRole("dialog", {}, DESCARGA));
    expect(await dialogo.findByText("Falta precio")).toBeInTheDocument();
    expect(escrituras(fetchMock).filter(([metodo]) => metodo === "PATCH")).toEqual([]);

    fireEvent.click(dialogo.getByRole("button", { name: "Marcar presentada" }));
    await waitFor(() =>
      expect(escrituras(fetchMock)).toContainEqual([
        "PATCH",
        PATCH,
        { status: "submitted", fecha_presentacion: diaISO(), expected_version: 4 },
      ]),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("si otra persona la presenta con el diálogo abierto, lo dice en vez de cerrarse", async () => {
    const { cliente, servidor } = montarFicha({ pursuit: PREPARANDO });
    await pulsar("Marcar presentada");
    const dialogo = within(await screen.findByRole("dialog", {}, DESCARGA));
    servidor.pursuit = { ...servidor.pursuit, status: "submitted", version: 5 };
    await cliente.invalidateQueries();
    expect(await dialogo.findByText(/ya la ha movido: está en «Presentada»/)).toBeInTheDocument();
    expect(dialogo.queryByRole("button", { name: "Marcar presentada" })).not.toBeInTheDocument();
  });

  it("lo que frena la entrega se cuenta y lleva al control", async () => {
    montarFicha({
      pursuit: PREPARANDO,
      api: { [`GET ${FICHA}/kit/control`]: { ...CONTROL, bloqueos: ["Falta precio"] } },
    });
    await pulsar("Un bloqueo más al presentar");
    expect(await screen.findByRole("tab", { name: /^Oferta/ })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("button", { name: /Control de entrega/ }, DESCARGA)).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("al completar el kit no saca un bloqueo que el control aún no ha releído", async () => {
    const CONTROL_DEL_KIT = {
      ...CONTROL,
      bloqueos: ["SOBRE A · DEUC: pendiente (sin asignar)."],
      requisitos: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: false }],
    };
    const { cliente, servidor } = montarFicha({
      pursuit: PREPARANDO,
      api: { [`GET ${FICHA}/kit`]: KIT_COMPLETO, [`GET ${FICHA}/kit/control`]: CONTROL_DEL_KIT },
    });
    expect(await screen.findByRole("button", { name: /bloqueo.* al presentar/ }, DESCARGA)).toBeInTheDocument();
    servidor.api[`GET ${FICHA}/kit/control`] = () => new Promise(() => undefined);
    void cliente.invalidateQueries();
    await waitFor(() => expect(screen.queryByRole("button", { name: /bloqueo.* al presentar/ })).toBeNull());
  });

  it("desde Presentada, la salida es registrar el resultado", async () => {
    montarFicha({ pursuit: { status: "submitted", decision: "go" } });
    await pulsar("Registrar resultado");
    expect(await screen.findByRole("dialog", { name: "Cerrar la oportunidad" }, DESCARGA)).toBeInTheDocument();
  });
});

describe("las cifras", TEST_LENTO, () => {
  it.each([
    [{ tender_importe: 188_131 }, "presupuesto"],
    [{ tender_importe: 227_638, presupuesto_sin_iva: 188_131 }, "presupuesto sin IVA"],
    [{ status: "won", decision: "go", awarded_amount_eur: 170_000, tender_importe: 188_131 }, "importe adjudicado"],
    [{ tender_importe: null }, "presupuesto"],
  ] as const)("el importe dice cuál es: %o", async (pursuit, rotulo) => {
    montarFicha({ pursuit });
    const termino = await screen.findByText(rotulo, { selector: "dt" }, DESCARGA);
    const valor = { presupuesto: pursuit.tender_importe == null ? "Sin publicar" : "188" }[rotulo as string];
    expect(termino.parentElement).toHaveTextContent(valor ?? (rotulo === "importe adjudicado" ? "170" : "188"));
  });

  it.each([
    [{ lote_numero: "3", lote_id: null, tender_importe: null }, "El lote 3 ya no figura publicado."],
    [{ lote_numero: "3", lote_id: 12, tender_importe: null }, "El anuncio no trae el importe del lote 3."],
    [{ tender_importe: 188_131 }, "No consta que vaya sin IVA"],
  ])("dice por qué falta o qué no se sabe de él: %o", async (pursuit, detalle) => {
    montarFicha({ pursuit });
    expect(await screen.findByText("presupuesto", { selector: "dt" }, DESCARGA)).toHaveTextContent(detalle);
  });

  it("presentada, dice cuándo se presentó y no que el plazo venció", async () => {
    montarFicha({
      pursuit: {
        status: "submitted",
        decision: "go",
        tender_deadline: "2024-05-02T12:00:00Z",
        submitted_at: "2024-05-01T10:00:00Z",
      },
    });
    const termino = await screen.findByText("oferta presentada", {}, DESCARGA);
    expect(termino.parentElement?.textContent?.replaceAll("\u00a0", " ")).toMatch(/1 may/);
    expect(screen.queryByText("acabó el plazo")).not.toBeInTheDocument();
  });
});

describe("para decidir", TEST_LENTO, () => {
  const RUTA = `${FICHA}/go-no-go`;
  const pintar = (data = matriz({ encaje: [4, "Lo nuestro"], capacidad: [2, null], competencia: [3, null] })) =>
    montarFicha({ pursuit: { status: "go_no_go" }, api: { [`GET ${RUTA}`]: data, [`PUT ${RUTA}`]: data } });

  it("enseña el total, el umbral y lo que sale según la API, sobre cuántos criterios", async () => {
    pintar();
    expect(await screen.findByLabelText("Puntuación total", {}, DESCARGA)).toHaveTextContent("3,33 de 5");
    expect(screen.getByText("Sale Go")).toBeInTheDocument();
    expect(screen.getByText("Provisional: 3 de 5 criterios puntuados. Sale Go desde 3,0.")).toBeInTheDocument();
    expect(screen.getByText("Lo nuestro")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Pesos de los criterios" })).toHaveAttribute(
      "href",
      "/equipo?tab=metodo#pesos",
    );
  });

  it("sin ningún criterio puntuado no enseña un total", async () => {
    pintar(matriz());
    expect(await screen.findByText("Puntúa al menos un criterio para ver qué sale.", {}, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByLabelText("Puntuación total")).toBeNull();
  });

  it("junto a cada criterio, lo que ya se sabe de él", async () => {
    montarFicha({
      pursuit: { status: "go_no_go" },
      api: {
        [`GET ${LICITACION}/competencia-esperada`]: {
          ofertas: { estimacion: 4 },
          incumbente: { adjudicatario: "Informática El Corte, S.L." },
          rivales: { items: [] },
        },
        [`GET ${FICHA}/costes`]: { lineas: [], margenes: [{ origen: "oferta_prevista", margen_pct: 0.0987 }] },
      },
    });
    expect(await screen.findByText("Cumple 7 de 9 requisitos.", {}, DESCARGA)).toBeInTheDocument();
    expect(
      await screen.findByText("Se esperan unas 4 ofertas. La última la ganó Informática El Corte, S.L."),
    ).toBeInTheDocument();
    expect(await screen.findByText(/^Margen del 9,9/)).toBeInTheDocument();
  });

  it("puntuar conserva el motivo que había", async () => {
    const { fetchMock } = pintar();
    const encaje = await screen.findByRole("group", { name: "Puntuación de «Encaje estratégico»" }, DESCARGA);
    fireEvent.click(within(encaje).getByRole("button", { name: "5 de 5" }));
    await waitFor(() =>
      expect(escrituras(fetchMock)).toContainEqual([
        "PUT",
        `${RUTA}?organization_id=7`,
        { criterio: "encaje", puntuacion: 5, motivo: "Lo nuestro" },
      ]),
    );
  });

  it("el motivo se anota con la puntuación que ya tiene, y sin puntuar no se ofrece", async () => {
    const { fetchMock } = pintar();
    await pulsar("Anotar el motivo de «Capacidad de ejecución»");
    expect(screen.queryByRole("button", { name: "Anotar el motivo de «Rentabilidad esperada»" })).toBeNull();
    escribir("Motivo de «Capacidad de ejecución»", " Falta un consultor ");
    await pulsar("Guardar");
    await waitFor(() =>
      expect(escrituras(fetchMock)).toContainEqual([
        "PUT",
        `${RUTA}?organization_id=7`,
        { criterio: "capacidad", puntuacion: 2, motivo: "Falta un consultor" },
      ]),
    );
    await waitFor(() => expect(screen.queryByLabelText("Motivo de «Capacidad de ejecución»")).toBeNull());
  });

  it("decidida, se lee con su motivo y avisa si contradice a los criterios", async () => {
    montarFicha({
      pursuit: PREPARANDO,
      api: {
        [`GET ${RUTA}`]: matriz({ encaje: [2, null] }, { recomendacion: "no_go", decision: "go", discrepa: true }),
      },
    });
    expect(await screen.findByRole("heading", { name: "Con qué se decidió" }, DESCARGA)).toBeInTheDocument();
    expect(screen.getByText("Encaja")).toBeInTheDocument();
    expect(await screen.findByText("Se decidió Go y los criterios dan No-Go")).toBeInTheDocument();
  });

  it("quien no puede escribir lee las puntuaciones sin controles", async () => {
    montarFicha({
      rol: "viewer",
      pursuit: { status: "go_no_go" },
      api: { [`GET ${RUTA}`]: matriz({ encaje: [4, null] }) },
    });
    expect(await screen.findByRole("img", { name: "4 de 5" }, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /^Puntuación de/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Anotar el motivo/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Añadir tarea" })).toBeNull();
  });

  it("ni se le ofrece decidir, mover la oportunidad o completar lo que falta", async () => {
    montarFicha({ rol: "viewer", pursuit: { status: "qualifying", responsible_user_id: null } });
    // Mirar sí puede.
    expect(await screen.findByRole("button", { name: /^Ver requisitos: / }, DESCARGA)).toBeInTheDocument();
    for (const name of [/^Decidir ya$/, /^Pasar a /, /^(Anotar|Asignar|Añadir|Completar): /]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
  });
});

// CU-07
describe("lo siguiente", TEST_LENTO, () => {
  const TAREAS = `GET ${FICHA}/tasks`;

  it("una tarea se da por hecha aquí, y deshacer la deja como estaba", async () => {
    const { fetchMock } = montarFicha({
      api: { [TAREAS]: [tarea({ estado: "en_curso" })], [`PATCH ${FICHA}/tasks/31`]: tarea({ estado: "hecha" }) },
    });
    await pulsar("Hecho: Pedir el DEUC");
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Tarea completada", expect.anything()));
    const opciones: unknown = vi.mocked(toast.success).mock.lastCall?.[1];
    (opciones as { action: { onClick: () => void } }).action.onClick();
    const estados = () =>
      escrituras(fetchMock)
        .filter(([metodo]) => metodo === "PATCH")
        .map(([, , cuerpo]) => (cuerpo as { estado: string }).estado);
    await waitFor(() => expect(estados()).toEqual(["hecha", "en_curso"]));
  });

  it("se corrige el texto de una tarea, y sin tocarlo no se manda", async () => {
    const { fetchMock } = montarFicha({
      api: { [TAREAS]: [tarea()], [`PATCH ${FICHA}/tasks/31`]: tarea({ titulo: "Pedir el DEUC firmado" }) },
    });
    const mandado = () =>
      escrituras(fetchMock)
        .filter(([metodo]) => metodo === "PATCH")
        .map(([, , cuerpo]) => (cuerpo as { titulo?: string }).titulo);
    await pulsar("Todas las tareas");
    fireEvent.click(await screen.findByRole("button", { name: "Editar" }, DESCARGA));
    fireEvent.click(screen.getByRole("button", { name: "Guardar tarea" }));
    await waitFor(() => expect(mandado()).toEqual([undefined]));

    fireEvent.click(await screen.findByRole("button", { name: "Editar" }, DESCARGA));
    escribir("Tarea", " Pedir el DEUC firmado ");
    fireEvent.click(screen.getByRole("button", { name: "Guardar tarea" }));
    await waitFor(() => expect(mandado()).toEqual([undefined, "Pedir el DEUC firmado"]));
  });

  it("si espera a otra lo dice, y no ofrece darla por hecha", async () => {
    montarFicha({ api: { [TAREAS]: [tarea({ dependencias: [32] }), tarea({ id: 32, titulo: "Firmar el DEUC" })] } });
    expect(await screen.findByText("Espera a: Firmar el DEUC", {}, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hecho: Pedir el DEUC" })).toBeNull();
  });

  it("sin tareas, lo que se escribió a mano se cierra con la versión que se veía", async () => {
    const { fetchMock } = montarFicha({ pursuit: { next_action: "Llamar al órgano", next_action_due: "2027-01-02" } });
    await pulsar("Hecho: Llamar al órgano");
    await waitFor(() =>
      expect(escrituras(fetchMock)).toContainEqual([
        "PATCH",
        PATCH,
        { next_action: null, next_action_due: null, expected_version: 4 },
      ]),
    );
  });

  it("si las tareas no llegan lo dice, y no que no haya nada pendiente", async () => {
    montarFicha({ api: { [TAREAS]: respuesta(500, { detail: "caída" }) } });
    expect(await screen.findByText("No se pudieron cargar las tareas", {}, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByText(/^Nada pendiente/)).toBeNull();
  });

  it("la fecha límite la publica el órgano: no se ofrece completarla", async () => {
    montarFicha();
    expect(await screen.findByRole("button", { name: /^Asignar: / }, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Fecha límite/ })).toBeNull();
  });
});

describe("corregir un dato", TEST_LENTO, () => {
  const CAMPO = "Oferta prevista, sin IVA (€)";

  it("la oferta prevista, con la misma regla que el formulario, y el foco vuelve", async () => {
    const { fetchMock } = montarFicha({ pursuit: { status: "go_no_go" } });
    await pulsar(/^Anotar: /);
    const campo = await screen.findByLabelText(CAMPO, {}, DESCARGA);
    await waitFor(() => expect(campo).toHaveFocus());
    fireEvent.change(campo, { target: { value: "12k" } });
    await pulsar("Guardar");
    expect(screen.getByRole("alert")).toHaveTextContent(/Escribe un importe en euros/);

    fireEvent.keyDown(campo, { key: "Escape" });
    await waitFor(() => expect(screen.queryByLabelText(CAMPO)).toBeNull());
    await waitFor(() => expect(screen.getByRole("button", { name: /^Anotar: / })).toHaveFocus());

    await pulsar(/^Anotar: /);
    fireEvent.change(await screen.findByLabelText(CAMPO), { target: { value: "170.000" } });
    await pulsar("Guardar");
    await waitFor(() =>
      expect(escrituras(fetchMock)).toContainEqual(["PATCH", PATCH, { offer_price_eur: 170_000, expected_version: 4 }]),
    );
  });

  it("el menú abre los demás; quitar el responsable manda null", async () => {
    const { fetchMock } = montarFicha({ pursuit: { responsible_user_id: 5, responsible_name: "Ana Gómez" } });
    const menu = () => screen.getByRole("button", { name: "Más acciones" });
    await waitFor(() => expect(menu()).toBeEnabled(), DESCARGA);
    fireEvent.keyDown(menu(), { key: "Enter" });
    expect(await screen.findByRole("menuitem", { name: "Ver la licitación" })).toHaveAttribute(
      "href",
      "/detalle?lic=2026%2F0410",
    );
    for (const nombre of ["Presentar al comité", "Descargar PDF", "Editar todos los campos", "Retirar…"]) {
      expect(screen.getByRole("menuitem", { name: nombre })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("menuitem", { name: "Cambiar de responsable" }));
    fireEvent.keyDown(await screen.findByRole("combobox", { name: "Responsable de la oportunidad" }, DESCARGA), {
      key: "Enter",
    });
    fireEvent.click(await screen.findByRole("option", { name: "Sin asignar" }));
    await waitFor(() =>
      expect(escrituras(fetchMock)).toContainEqual([
        "PATCH",
        PATCH,
        { responsible_user_id: null, expected_version: 4 },
      ]),
    );
  });
});
