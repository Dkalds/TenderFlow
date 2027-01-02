import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { AdjudicacionDetectada } from "@/components/pursuits/adjudicacion-detectada";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { EvidenceRef } from "@/lib/api-types";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

// El visor real pide la página a la API; aquí basta con saber qué página abre.
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: ({ cita }: { cita: EvidenceRef | null }) =>
    cita ? (
      <div role="dialog">
        Documento {cita.documento_id} · página {cita.page_number}
      </div>
    ) : null,
}));

const rol = vi.hoisted(() => ({ activo: "member" }));
vi.mock("@/hooks/use-organization", () => ({ useRolActivo: () => rol.activo }));
beforeEach(() => {
  rol.activo = "member";
});

const mutateAsync = vi.fn().mockResolvedValue({});
vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  useUpdatePursuit: () => ({ mutateAsync, isPending: false }),
}));

type Adjudicacion = NonNullable<Pursuit["adjudicacion"]>;
type Puntuaciones = NonNullable<Adjudicacion["puntuaciones"]>;
type Lote = Puntuaciones["lotes"][number];

const ADJUDICATARIO = {
  nombre: "Consultora Uno",
  nif: "B00000000",
  importe_adjudicado: 120000,
  fecha_adjudicacion: "2026-08-20",
  n_ofertas_recibidas: 3,
  lote_id: null,
};

/** Una oferta presentada cuyo expediente se adjudicó, más lo que cambie el caso. */
const oportunidad = (adjudicacion: Partial<Adjudicacion> = {}, extra: Partial<Pursuit> = {}) =>
  ({
    id: 1,
    status: "submitted",
    submitted_at: "2026-08-01T10:00:00Z",
    version: 4,
    adjudicacion: {
      estado_licitacion: "ADJ",
      adjudicatarios: [ADJUDICATARIO],
      importe_total: 120000,
      importe_sugerido: 120000,
      n_ofertas: 3,
      cierre_pendiente: true,
      ...adjudicacion,
    },
    ...extra,
  }) as Pursuit;

const montar = (...args: Parameters<typeof oportunidad>) =>
  render(<AdjudicacionDetectada pursuit={oportunidad(...args)} />);
const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const motivo = () => screen.getByRole("combobox", { name: "Motivo de la pérdida" });
const elegirMotivo = (value: string) => fireEvent.change(motivo(), { target: { value } });
/** Lo que se mandó al cerrar, que ha de ser una sola petición. */
const enviado = () => {
  expect(mutateAsync).toHaveBeenCalledTimes(1);
  return mutateAsync.mock.calls[0][0];
};

describe("AdjudicacionDetectada", () => {
  it("no renderiza nada sin adjudicación publicada", () => {
    const { container } = render(<AdjudicacionDetectada pursuit={oportunidad({}, { adjudicacion: null })} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("muestra el adjudicatario y, sin propuesta del backend, no preselecciona ningún resultado", () => {
    montar();
    expect(screen.getByText("Este expediente ya se adjudicó")).toBeInTheDocument();
    expect(screen.getByText("Consultora Uno")).toBeInTheDocument();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.getByText(/Outvey no sabe cuál de estas empresas es la tuya/)).toBeInTheDocument();
  });

  it("cierra como ganada mandando el importe adjudicado y la versión esperada", () => {
    montar();
    pulsar(/Cerrar como ganada/);
    expect(enviado()).toMatchObject({ outcome: "won", awarded_amount_eur: 120000, expected_version: 4 });
  });

  it.each([
    ["cierra con lo que ganamos, no con la suma de los lotes", 490000, /Importe adjudicado si la ganaste: 490\.000/],
    ["sin saber cuál es la nuestra no manda importe y lo dice", null, /anota tú el importe adjudicado/],
  ])("con varias adjudicaciones %s", (_caso, importe_sugerido, aviso) => {
    const { container } = montar({
      adjudicatarios: [
        { ...ADJUDICATARIO, importe_adjudicado: 90000 },
        { ...ADJUDICATARIO, nombre: "Nosotros SL", importe_adjudicado: 490000 },
      ],
      importe_total: 580000,
      importe_sugerido,
    });
    expect(container).toHaveTextContent(aviso);
    pulsar(/Cerrar como ganada/);
    expect(enviado()).toMatchObject({ outcome: "won", awarded_amount_eur: importe_sugerido });
  });

  it("si se persigue un lote, dice que se adjudicó el lote", () => {
    montar({}, { lote_numero: "2" });
    expect(screen.getByText("Este lote ya se adjudicó")).toBeInTheDocument();
  });

  it("cierra con la fecha publicada de la adjudicación, y se puede corregir", () => {
    montar({ fecha_adjudicacion: "2026-08-20" });
    const cierre = screen.getByLabelText("Resuelta el");
    expect(cierre).toHaveValue("2026-08-20");
    fireEvent.change(cierre, { target: { value: "2026-08-25" } });
    pulsar(/Cerrar como ganada/);
    expect(enviado()).toMatchObject({ outcome: "won", fecha_cierre: "2026-08-25" });
  });

  it("cerrar como perdida obliga a elegir motivo y no manda el importe del contrato", () => {
    montar();
    pulsar(/Cerrar como perdida/);
    expect(motivo()).toHaveValue("");
    expect(screen.getByRole("button", { name: /Confirmar como perdida/ })).toBeDisabled();

    elegirMotivo("solvencia");
    pulsar(/Confirmar como perdida/);
    expect(enviado()).toMatchObject({ outcome: "lost", outcome_reason_code: "solvencia", expected_version: 4 });
    expect(enviado()).not.toHaveProperty("awarded_amount_eur");
  });

  // Tampoco se puede confirmar lo que proponga el NIF.
  it.each([undefined, "won"] as const)(
    "sin oferta presentada explica el bloqueo y ofrece retirar (propuesta: %s)",
    (resultado_sugerido) => {
      montar({ resultado_sugerido }, { status: "qualifying" });
      expect(screen.queryByRole("button", { name: /Cerrar como ganada/ })).toBeNull();
      expect(screen.queryByRole("radio")).toBeNull();
      expect(screen.getByText(/Oferta presentada/)).toBeInTheDocument();

      pulsar(/Marcar como retirada/);
      // CU-06: retirar pide siempre la causa.
      expect(mutateAsync).not.toHaveBeenCalled();
      expect(screen.getByRole("button", { name: "Confirmar retirada" })).toBeDisabled();
      pulsar("Rival instalado");
      pulsar("Confirmar retirada");
      expect(enviado()).toMatchObject({ status: "withdrawn", outcome_reason_code: "rival_instalado" });
    },
  );

  it("una renovación anticipada enseña quién tiene el contrato y no invita a retirarla (CU-43)", () => {
    montar({ renovacion_anticipada: true }, { status: "identified" });
    expect(screen.getByRole("heading", { name: "Quién tiene el contrato ahora" })).toBeInTheDocument();
    expect(screen.getByText("Consultora Uno")).toBeInTheDocument();
    expect(screen.getByText(/se vuelva a licitar/)).toBeInTheDocument();
    expect(screen.queryByText(/ya se adjudicó/)).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("en una oportunidad ya cerrada la adjudicación es sólo contexto", () => {
    montar({ cierre_pendiente: false }, { status: "won" });
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText(/ya está cerrada/)).toBeInTheDocument();
  });

  describe("con resultado sugerido por NIF (S2.1)", () => {
    const opcion = (name: string) => screen.getByRole("radio", { name });

    it("preselecciona la propuesta y no cierra hasta que alguien confirma", () => {
      montar({ resultado_sugerido: "won" });
      expect(opcion("La ganamos")).toBeChecked();
      expect(opcion("La perdimos")).not.toBeChecked();
      expect(mutateAsync).not.toHaveBeenCalled();

      pulsar(/Confirmar como ganada/);
      expect(enviado()).toMatchObject({ outcome: "won", awarded_amount_eur: 120000, expected_version: 4 });
    });

    it("preselecciona también «perdida» cuando es lo que dice el NIF", () => {
      montar({ resultado_sugerido: "lost" });
      expect(opcion("La perdimos")).toBeChecked();
      expect(screen.getByRole("button", { name: /Confirmar como perdida/ })).toBeInTheDocument();
    });

    it("la persona puede contradecir la propuesta antes de confirmar", () => {
      montar({ resultado_sugerido: "won" });
      fireEvent.click(opcion("La perdimos"));
      expect(opcion("La perdimos")).toBeChecked();
      elegirMotivo("tecnica");
      pulsar(/Confirmar como perdida/);

      expect(enviado().outcome).toBe("lost");
      expect(enviado()).not.toHaveProperty("awarded_amount_eur");
    });

    it("no arrastra la elección de una oportunidad a la siguiente", () => {
      // La ruta reutiliza el componente al saltar de ficha en ficha.
      const { rerender } = montar({ resultado_sugerido: "won" });
      fireEvent.click(opcion("La perdimos"));

      rerender(<AdjudicacionDetectada pursuit={oportunidad({ resultado_sugerido: "won" }, { id: 2 })} />);
      expect(opcion("La ganamos")).toBeChecked();
    });
  });
});

describe("puntuaciones del acta", () => {
  const criterio = (nombre: string, puntos: number, maximo: number, es_precio: boolean, pagina: number) => ({
    nombre,
    puntos,
    maximo,
    es_precio,
    documento_id: 50,
    pagina,
    cita: `${nombre} ${puntos}`,
  });
  const fila = (licitador: string, total: number | null, criterios: Lote["filas"][number]["criterios"] = []) => ({
    licitador,
    licitador_normalizado: licitador.toLowerCase(),
    total,
    oferta: null,
    documento_id: 50,
    pagina: 3,
    excluida: total === null,
    criterios,
  });
  const diferencia = (nombre: string | null, puntos: number, maximo: number | null, pagina: number) => ({
    criterio: nombre,
    diferencia: puntos,
    maximo,
    es_precio: nombre === null ? null : nombre === "Precio",
    documento_id: 50,
    pagina,
  });

  const lote = (cambios: Partial<Lote> = {}): Lote => ({
    lote_numero: "1",
    filas: [
      fila("Consultora Uno", 95, [criterio("Precio", 65, 65, true, 3), criterio("Técnica", 30, 30, false, 4)]),
      fila("Mi Empresa SL", 74.5, [criterio("Precio", 46.5, 65, true, 3), criterio("Técnica", 28, 30, false, 4)]),
      fila("Otra SA", null),
    ],
    fila_ganadora: 0,
    ganadora_es_mayor_puntuacion: false,
    fila_propia: 1,
    fila_propia_confirmada: true,
    diferencia: [
      diferencia("Precio", -18.5, 65, 3),
      diferencia("Técnica", -2, 30, 4),
      diferencia(null, -20.5, null, 5),
    ],
    motivo_sugerido: "precio",
    ...cambios,
  });
  const SIN_FILA_PROPIA = { fila_propia: null, fila_propia_confirmada: false, motivo_sugerido: null };

  const montarActa = (lotes: Lote[], extra?: Partial<Pursuit>) =>
    montar({ puntuaciones: { estado: "ok", lotes } }, extra);
  const licitador = (name: RegExp) => within(screen.getByRole("row", { name }));

  it("pinta una tabla por lote con caption, cabeceras «sobre N» y el total", () => {
    montarActa([lote(), lote({ lote_numero: "2" })]);

    const tabla = within(screen.getByRole("table", { name: "Puntuaciones del acta de la mesa · Lote 1" }));
    expect(screen.getByRole("table", { name: "Puntuaciones del acta de la mesa · Lote 2" })).toBeInTheDocument();
    for (const name of ["Precio sobre 65", "Técnica sobre 30", "Total"]) {
      expect(tabla.getByRole("columnheader", { name })).toBeInTheDocument();
    }
    const propia = within(tabla.getByRole("row", { name: /Mi Empresa SL/ }));
    expect(propia.getByText("46,5")).toBeInTheDocument();
    expect(propia.getByText("74,5")).toBeInTheDocument();
  });

  it("marca con texto la fila ganadora, la propia y la excluida, sin ofrecer cambiar la propia ya confirmada", () => {
    montarActa([lote()]);
    expect(licitador(/Consultora Uno/).getByText("Ganadora")).toBeInTheDocument();
    expect(licitador(/Mi Empresa SL/).getByText("Tu empresa")).toBeInTheDocument();
    expect(licitador(/Otra SA/).getByText("Excluida")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Esta es mi empresa/ })).toBeNull();
  });

  it("sin adjudicatario que case, rotula «Mayor puntuación» y no «Ganadora»", () => {
    montarActa([lote({ ganadora_es_mayor_puntuacion: true })]);
    expect(licitador(/Consultora Uno/).getByText("Mayor puntuación")).toBeInTheDocument();
    expect(licitador(/Consultora Uno/).queryByText("Ganadora")).toBeNull();
    expect(screen.getByText(/Frente a la de mayor puntuación/)).toBeInTheDocument();
  });

  it("dice la diferencia con la ganadora, y cada cifra enlaza a su página del acta", () => {
    montarActa([lote()]);
    const precio = screen.getByRole("button", { name: /^Precio −18,5 de 65/ });
    expect(precio.closest("p")?.textContent).toContain("Precio −18,5 de 65 · Técnica −2 de 30 · Total −20,5");
    // Parte línea: el `Button` base es `whitespace-nowrap` y un criterio largo desbordaría a 375 px.
    expect(precio).toHaveClass("whitespace-normal", "text-left", "h-auto");
    expect(precio).not.toHaveClass("whitespace-nowrap");

    pulsar(/^Técnica −2 de 30/);
    expect(screen.getByRole("dialog")).toHaveTextContent("Documento 50 · página 4");
    pulsar(/^Total −20,5/);
    expect(screen.getByRole("dialog")).toHaveTextContent("Documento 50 · página 5");
  });

  it("dos criterios con el mismo nombre se pintan los dos, sin claves repetidas", () => {
    const consola = vi.spyOn(console, "error").mockImplementation(() => {});
    montarActa([lote({ diferencia: [diferencia("Mejoras", -1, 5, 6), diferencia("Mejoras", -2, 5, 7)] })]);

    expect(screen.getAllByRole("button", { name: /^Mejoras −/ })).toHaveLength(2);
    expect(consola.mock.calls.flat().join(" ")).not.toMatch(/same key/);
  });

  const FILA_ACTA = { fila_acta: { lote_numero: "1", licitador_normalizado: "mi empresa sl" } };

  it("«Esta es mi empresa» sale una vez por licitador y manda el PATCH con fila_acta", () => {
    montarActa([lote({ ...SIN_FILA_PROPIA, diferencia: [] })]);
    expect(screen.getAllByRole("button", { name: /^Esta es mi empresa/ })).toHaveLength(3);
    pulsar("Esta es mi empresa: Mi Empresa SL");
    expect(enviado()).toMatchObject(FILA_ACTA);
  });

  it("con el rol de solo lectura se ve lo publicado y quién tiene que cerrarla, sin nada que pulsar", () => {
    rol.activo = "viewer";
    montarActa([lote({ ...SIN_FILA_PROPIA, diferencia: [] })]);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("Falta que tu equipo cierre la oportunidad.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Cerrar como|Esta es mi empresa/ })).toBeNull();
    expect(screen.queryByText(/Marca tu empresa/)).toBeNull();
  });

  it("con propuesta sin confirmar pregunta «¿Es esta tu empresa?»", () => {
    montarActa([lote({ fila_propia_confirmada: false })]);
    const propia = licitador(/Mi Empresa SL/);
    expect(propia.getByText("¿Es esta tu empresa?")).toBeInTheDocument();
    expect(propia.queryByText("Tu empresa")).toBeNull();
    fireEvent.click(propia.getByRole("button", { name: /^Confirmar/ }));
    expect(enviado()).toMatchObject(FILA_ACTA);
  });

  it.each([
    ["pendiente", "Todavía no hemos leído el acta de la mesa de este expediente"],
    ["sin_acta", "No hemos encontrado el acta de la mesa de este expediente"],
    ["sin_tabla", "El acta de la mesa no dice quién se presentó"],
    ["error", "No se pudo leer el acta de la mesa; puedes consultarla en el portal del organismo"],
  ] as const)("estado %s", (estado, texto) => {
    montar({ puntuaciones: { estado, lotes: [] } });
    expect(screen.getByText(texto)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("cerrar como perdida preselecciona el motivo sugerido", () => {
    montarActa([lote()]);
    pulsar(/Cerrar como perdida/);
    expect(motivo()).toHaveValue("precio");
    expect(screen.getByText(/Propuesto por las puntuaciones del acta/)).toBeInTheDocument();
    pulsar(/Confirmar como perdida/);
    expect(enviado()).toMatchObject({ outcome: "lost", outcome_reason_code: "precio" });
  });

  it.each([
    // La API acota `lotes` al de la oportunidad y normaliza su número («Lote 2» -> «2»).
    [
      "sale del lote de la oportunidad, aunque se escriba distinto",
      [lote({ lote_numero: "2", motivo_sugerido: "tecnica" })],
      { lote_numero: "Lote 2" },
      "tecnica",
    ],
    [
      "sale del lote donde está la fila propia",
      [lote(SIN_FILA_PROPIA), lote({ lote_numero: "2", motivo_sugerido: "tecnica" })],
      {},
      "tecnica",
    ],
    // Proponer el motivo de un lote sería proponer el de otro contrato.
    [
      "no se propone con la fila propia en varios lotes que no coinciden",
      [lote(), lote({ lote_numero: "2", motivo_sugerido: "tecnica" })],
      {},
      "",
    ],
  ])("el motivo sugerido %s", (_caso, lotes, extra, esperado) => {
    montarActa(lotes, extra);
    pulsar(/Cerrar como perdida/);
    expect(motivo()).toHaveValue(esperado);
  });

  it("sin puntuaciones la tarjeta sigue como antes", () => {
    montar({ puntuaciones: null });
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/acta/)).toBeNull();
    expect(screen.getByRole("button", { name: /Cerrar como ganada/ })).toBeInTheDocument();
  });
});
