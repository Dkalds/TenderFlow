/**
 * CU-23. La respuesta a una pregunta, en pantalla: qué filtros se aplicaron, qué es
 * seguro y qué no, y cómo se llega de una cifra a sus contratos.
 */

import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/hooks/use-meta-filters", () => ({
  useMetaFilters: () => ({ data: { procedimiento: [{ codigo: "1", etiqueta: "Abierto", descripcion: null }] } }),
}));
vi.mock("@/hooks/use-pursuits", () => ({ useLicitacionesConPursuit: () => ({ data: new Map() }) }));
vi.mock("@/hooks/use-abrir-oportunidad", () => ({ useAbrirOportunidad: () => ({ abrir: vi.fn(), abriendo: false }) }));
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => <button type="button">Seguir</button> }));
const descargarBlob = vi.hoisted(() => vi.fn());
vi.mock("@/lib/export", async (original) => ({ ...(await original<typeof import("@/lib/export")>()), descargarBlob }));
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: ({ cita }: { cita: { documento_id: number; page_number: number } | null }): ReactNode =>
    cita && (
      <div role="dialog">
        documento {cita.documento_id}, página {cita.page_number}
      </div>
    ),
}));

import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import type { Respuesta } from "../_hooks/use-preguntas";
import type { Contrato } from "../_lib/ficha";
import { InvestigadorRespuesta } from "../_components/investigador-respuesta";
import { InvestigadorSearchBar } from "../_components/investigador-search-bar";

function contrato(extra: Partial<Contrato> = {}): Contrato {
  return {
    id_externo: "EXP-1",
    titulo: "Mantenimiento SAP",
    organo: "INTA",
    estado: "ADJ",
    ccaa: "Madrid",
    fecha_publicacion: "2025-03-10",
    fecha_limite: null,
    fecha_adjudicacion: "2025-06-02",
    vence: null,
    adjudicatarias: ["ACME SL"],
    presupuesto: 100000,
    adjudicado: 80000,
    baja_pct: 20,
    baja_base: 100000,
    baja_adjudicado: 80000,
    tarifa: null,
    dudas: [],
    ...extra,
  };
}

function respuesta(extra: Partial<Respuesta> = {}): Respuesta {
  return {
    salida: "resultado",
    motivo: null,
    asunto: null,
    otra_pregunta: false,
    total: 0,
    total_dudosos: 0,
    contratos: [],
    dudosos: [],
    cercanos: [],
    ranking: [],
    cifras: [],
    avisos: [],
    organismos: [],
    sin_resolver: [],
    ...extra,
  };
}

function preguntas(extra: Partial<PreguntasInvestigador> = {}): PreguntasInvestigador {
  return {
    activas: true,
    modo: "pregunta",
    caida: null,
    respuesta: respuesta(),
    contratos: [],
    ficha: { tecnologias: ["SAP"] },
    anteriores: [],
    cargando: false,
    leyendo: false,
    actualizando: false,
    error: null,
    reintentar: vi.fn(),
    corregir: vi.fn(),
    mostrarMas: null,
    cargandoMas: false,
    comoPalabras: vi.fn(),
    nueva: vi.fn(),
    ...extra,
  };
}

function verRespuesta(p: PreguntasInvestigador, onAlternar = vi.fn()) {
  render(<InvestigadorRespuesta preguntas={p} seleccion={[]} seleccionLlena={false} onAlternar={onAlternar} />);
}

function verCaja(p: PreguntasInvestigador, extra: Partial<Parameters<typeof InvestigadorSearchBar>[0]> = {}) {
  const props = {
    texto: "SAP en defensa",
    onTextoChange: vi.fn(),
    onSubmit: vi.fn(),
    busy: false,
    history: [],
    ambito: [],
    ambitoAplicado: true,
    onAmbitoAplicadoChange: vi.fn(),
    entendido: [],
    onQuitarFiltro: vi.fn(),
    hayQuitados: false,
    talCual: false,
    onBuscarTalCual: vi.fn(),
    onLeerFrase: vi.fn(),
    preguntas: p,
    ...extra,
  };
  render(<InvestigadorSearchBar {...props} />);
  return props;
}

/** El texto con espacios corrientes: los importes llevan uno que no parte línea. */
const texto = (elemento: HTMLElement) => elemento.textContent!.replace(/\u00a0/g, " ");

afterEach(() => {
  cleanup();
  descargarBlob.mockReset();
});

describe("la caja", () => {
  it("dice que la IA lee la frase y deja no usarla antes de enviar nada", () => {
    const p = preguntas({ respuesta: null, ficha: null });
    verCaja(p);
    expect(screen.getByRole("button", { name: "Preguntar" })).toBeEnabled();
    expect(screen.getByText(/La IA lee tu frase/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Buscar como palabras" }));
    expect(p.comoPalabras).toHaveBeenCalled();
  });

  it("cada filtro entendido se quita por separado", () => {
    const p = preguntas({ ficha: { tecnologias: ["SAP"], baja_min: 20, procedimiento: ["1"] } });
    verCaja(p);
    expect(screen.getByText("Procedimiento: Abierto")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Quitar el filtro «Baja: desde 20%»" }));
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"], procedimiento: ["1"] });
  });

  it("enseña qué organismos entraron por el ministerio", () => {
    verCaja(preguntas({ respuesta: respuesta({ organismos: ["INTA", "ISDEFE"] }) }));
    expect(screen.getByText("2 organismos incluidos")).toBeInTheDocument();
    expect(screen.getByText("ISDEFE")).toBeInTheDocument();
  });

  it("dice de qué frases parte y deja empezar otra, con el foco en la caja", () => {
    const p = preguntas({ anteriores: ["SAP en defensa", "¿y en Madrid?"] });
    verCaja(p);
    expect(screen.getByText("«SAP en defensa», «¿y en Madrid?»")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Nueva pregunta" }));
    expect(p.nueva).toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "Busca o pregunta" })).toHaveFocus();
  });

  it("mientras lee no dice a qué sigue: aún no se sabe si es otra pregunta", () => {
    verCaja(preguntas({ anteriores: ["SAP en defensa"], leyendo: true }));
    expect(screen.queryByText("Sigue a")).toBeNull();
  });

  it("avisa de que el ámbito de la barra no acota las preguntas", () => {
    verCaja(preguntas(), { ambito: ["Madrid"] });
    expect(screen.getByText(/El ámbito de la barra no se aplica a las preguntas/)).toBeInTheDocument();
    expect(screen.queryByText("Ámbito aplicado")).toBeNull();
  });

  it("si la IA no está, dice que se buscaron las palabras y deja reintentar", () => {
    const p = preguntas({ modo: "palabras", caida: "ia_no_disponible", respuesta: null, ficha: null });
    verCaja(p, { ambito: ["Madrid"] });
    expect(screen.getByText(/La IA no ha respondido/)).toBeInTheDocument();
    expect(screen.getByText("Ámbito aplicado")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Volver a preguntar" }));
    expect(p.reintentar).toHaveBeenCalled();
  });

  it("una palabra suelta se busca sin dar explicaciones", () => {
    verCaja(preguntas({ modo: "palabras", caida: "atajo", respuesta: null, ficha: null }));
    expect(screen.queryByText(/La IA no ha respondido/)).toBeNull();
  });
});

describe("la espera y las salidas sin lista", () => {
  it("mientras lee la frase lo dice, y ofrece no esperar", () => {
    const p = preguntas({ cargando: true, leyendo: true, respuesta: null, ficha: null });
    verRespuesta(p);
    expect(screen.getByText("Leyendo tu pregunta…")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Buscar como palabras" }));
    expect(p.comoPalabras).toHaveBeenCalled();
  });

  it("un fallo se puede reintentar", () => {
    const p = preguntas({ error: new Error("x"), respuesta: null });
    verRespuesta(p);
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(p.reintentar).toHaveBeenCalled();
  });

  it("lo que no se publica se dice, y no se sustituye por una lista", () => {
    verRespuesta(preguntas({ respuesta: respuesta({ salida: "sin_datos", motivo: "Los sueldos no se publican." }) }));
    expect(screen.getByText("Eso no se publica")).toBeInTheDocument();
    expect(screen.getByText("Los sueldos no se publican.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buscar como palabras" })).toBeNull();
  });

  it("un lector de pantalla oye la respuesta en la misma región que la espera", () => {
    const ver = (p: PreguntasInvestigador) => (
      <InvestigadorRespuesta preguntas={p} seleccion={[]} seleccionLlena={false} onAlternar={vi.fn()} />
    );
    const { rerender } = render(ver(preguntas({ cargando: true, leyendo: true, respuesta: null })));
    const region = screen.getByRole("status");
    expect(region).toHaveTextContent("Leyendo la pregunta");
    rerender(ver(preguntas({ respuesta: respuesta({ total: 12 }), contratos: [contrato()] })));
    expect(screen.getByRole("status")).toBe(region);
    expect(region).toHaveTextContent("Respuesta: 12 contratos");
    rerender(ver(preguntas({ respuesta: respuesta({ salida: "sin_datos" }) })));
    expect(region).toHaveTextContent("Respuesta: eso no se publica");
  });

  it("lo que aún no se sabe filtrar ofrece buscarlo como palabras", () => {
    verRespuesta(preguntas({ respuesta: respuesta({ salida: "no_cubierto", motivo: "Solvencia exigida" }) }));
    expect(screen.getByText("Todavía no sé filtrar por eso")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Buscar como palabras" })).toBeInTheDocument();
  });
});

describe("el listado", () => {
  it("cada contrato enseña los importes que explican su baja", () => {
    verRespuesta(preguntas({ respuesta: respuesta({ total: 1 }), contratos: [contrato()] }));
    expect(screen.getByRole("heading", { name: "1 contrato" })).toBeInTheDocument();
    const tarjeta = texto(screen.getByRole("article"));
    expect(tarjeta).toContain("Presupuesto 100.000 €");
    expect(tarjeta).toContain("Adjudicado 80.000 €");
    expect(tarjeta).toContain("Baja 20,0%");
    expect(tarjeta).toContain("Adjudicado el 2 jun 2025");
    expect(tarjeta).toContain("ACME SL");
  });

  it("la baja de un lote va con los importes de ese lote", () => {
    verRespuesta(
      preguntas({
        respuesta: respuesta({ total: 1 }),
        contratos: [contrato({ baja_pct: 50, baja_base: 10000, baja_adjudicado: 5000 })],
      }),
    );
    expect(texto(screen.getByRole("article"))).toMatch(/Baja 50,0% \(10\.?000 € → 5\.?000 €\)/);
  });

  it("los dudosos van aparte, con su motivo dicho una sola vez si es el mismo", () => {
    verRespuesta(
      preguntas({
        respuesta: respuesta({
          total_dudosos: 2,
          dudosos: [
            contrato({ id_externo: "D1", dudas: ["iva_desconocido"] }),
            contrato({ id_externo: "D2", dudas: ["iva_desconocido"] }),
          ],
        }),
      }),
    );
    expect(screen.getByRole("heading", { name: "Ningún contrato confirmado" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "2 dudosos" })).toBeInTheDocument();
    expect(screen.getAllByText(/No consta si el presupuesto lleva IVA/)).toHaveLength(1);
  });

  it("si solo se enseña una parte de los dudosos, lo dice", () => {
    verRespuesta(
      preguntas({ respuesta: respuesta({ total_dudosos: 40, dudosos: [contrato({ dudas: ["iva_desconocido"] })] }) }),
    );
    expect(screen.getByText(/Solo el primero/)).toBeInTheDocument();
  });

  it("los más cercanos solo salen cuando no hay ninguno", () => {
    verRespuesta(preguntas({ respuesta: respuesta({ cercanos: [contrato({ baja_pct: 14 })] }) }));
    expect(screen.getByRole("heading", { name: "Ningún contrato cumple todo lo que pides" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Los más cercanos" })).toBeInTheDocument();
  });

  it("dice qué nombre no está en ningún contrato, y lo que la respuesta no cubre", () => {
    verRespuesta(
      preguntas({
        respuesta: respuesta({ sin_resolver: ["Acmee"], avisos: [{ tipo: "pliegos_leidos", n: 84, de: 1560 }] }),
      }),
    );
    expect(screen.getByText("«Acmee» no aparece en ningún contrato.")).toBeInTheDocument();
    expect(screen.getByText("Hemos leído 1560 pliegos; 84 traen precio por hora.")).toBeInTheDocument();
  });

  it("la tarifa se comprueba en la página del pliego", async () => {
    verRespuesta(
      preguntas({
        respuesta: respuesta({ total: 1 }),
        contratos: [contrato({ tarifa: { perfil: "Jefe de proyecto", eur_hora: 62.5, documento_id: 7, pagina: 12 } })],
      }),
    );
    expect(texto(screen.getByRole("article"))).toContain("Jefe de proyecto: 62,50 €/hora");
    fireEvent.click(screen.getByRole("button", { name: "Ver en el pliego, p. 12" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("documento 7, página 12");
  });

  it("ordenar y pedir más no pasan por la IA", () => {
    const p = preguntas({
      respuesta: respuesta({ total: 30 }),
      contratos: [contrato(), contrato({ id_externo: "EXP-2" })],
      mostrarMas: vi.fn(),
    });
    verRespuesta(p);
    fireEvent.click(screen.getByRole("button", { name: "Mayor importe" }));
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"], orden: "importe" });
    fireEvent.click(screen.getByRole("button", { name: "Mostrar más" }));
    expect(p.mostrarMas).toHaveBeenCalled();
  });

  it("ordenar por baja aparta las dudosas: solo se ofrece si ya se pregunta por la baja", () => {
    verRespuesta(preguntas({ respuesta: respuesta({ total: 30 }), contratos: [contrato()] }));
    expect(screen.queryByRole("button", { name: "Mayor baja" })).toBeNull();
    cleanup();
    verRespuesta(preguntas({ ficha: { baja_min: 20 }, respuesta: respuesta({ total: 30 }), contratos: [contrato()] }));
    expect(screen.getByRole("button", { name: "Mayor baja" })).toBeInTheDocument();
  });

  it("si el orden pedido deja la lista vacía, se puede volver al de antes", () => {
    const p = preguntas({
      ficha: { tecnologias: ["SAP"], orden: "baja" },
      respuesta: respuesta({ total_dudosos: 1, dudosos: [contrato({ dudas: ["iva_desconocido"] })] }),
    });
    verRespuesta(p);
    fireEvent.click(screen.getByRole("button", { name: "Más recientes" }));
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"], orden: "recientes" });
  });

  it("si falla «Mostrar más», lo que había sigue y se puede reintentar", () => {
    const p = preguntas({ respuesta: respuesta({ total: 30 }), contratos: [contrato()], error: new Error("x") });
    verRespuesta(p);
    expect(screen.getByRole("heading", { name: "30 contratos" })).toBeInTheDocument();
    expect(screen.queryByText("No se pudo responder a tu pregunta")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(p.reintentar).toHaveBeenCalled();
  });

  it("un contrato se marca para preguntarle al asistente", () => {
    const onAlternar = vi.fn();
    const uno = contrato();
    verRespuesta(preguntas({ respuesta: respuesta({ total: 1 }), contratos: [uno] }), onAlternar);
    fireEvent.click(screen.getByRole("button", { name: "Preguntar por este" }));
    expect(onAlternar).toHaveBeenCalledWith(uno);
  });

  it("el CSV lleva los confirmados y los dudosos, y dice cuáles son cuáles", async () => {
    verRespuesta(
      preguntas({
        respuesta: respuesta({
          total: 1,
          total_dudosos: 1,
          dudosos: [contrato({ id_externo: "D1", dudas: ["iva_desconocido"] })],
        }),
        contratos: [contrato()],
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Exportar CSV" }));
    await waitFor(() => expect(descargarBlob).toHaveBeenCalled());
    const lineas = (await (descargarBlob.mock.calls[0][1] as Blob).text()).trim().split(/\r?\n/);
    expect(lineas).toHaveLength(3);
    expect(lineas[2]).toContain("No consta si el presupuesto lleva IVA");
  });
});

describe("rankings y cifras", () => {
  it("de cada empresa se llega a sus contratos", () => {
    const p = preguntas({
      ficha: { tecnologias: ["SAP"], salida: "ranking_empresas" },
      respuesta: respuesta({ ranking: [{ clave: "1", nombre: "ACME SL", contratos: 3, importe: 250000 }] }),
    });
    verRespuesta(p);
    expect(screen.getByRole("heading", { name: "Empresas con más contratos ganados" })).toBeInTheDocument();
    const fila = within(screen.getByRole("table")).getAllByRole("row")[1];
    expect(texto(fila)).toContain("250.000 €");
    fireEvent.click(within(fila).getByRole("button", { name: "ACME SL" }));
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"], empresas: ["ACME SL"] });
  });

  it("una cifra dice con cuántos contratos se calculó y lleva a ellos", () => {
    const p = preguntas({
      ficha: { salida: "baja_media" },
      respuesta: respuesta({ cifras: [{ anio: null, valor: 18.25, contratos: 40 }] }),
    });
    verRespuesta(p);
    expect(screen.getByText("Baja media")).toBeInTheDocument();
    expect(screen.getByText(/18,3|18,2/)).toBeInTheDocument();
    expect(screen.getByText("De 40 contratos")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver los contratos" }));
    expect(p.corregir).toHaveBeenCalledWith({ baja_min: -100 });
  });

  it("dice qué más sale al abrir una fila del ranking", () => {
    const ranking = [{ clave: "1", nombre: "Ministerio de Defensa", contratos: 3, importe: null }];
    verRespuesta(preguntas({ ficha: { salida: "ranking_organos" }, respuesta: respuesta({ ranking }) }));
    expect(screen.getByText(/salen también los contratos de los que dependen de él/)).toBeInTheDocument();
    cleanup();
    verRespuesta(preguntas({ ficha: { salida: "ranking_empresas" }, respuesta: respuesta({ ranking }) }));
    expect(screen.getByText(/otras con un nombre parecido/)).toBeInTheDocument();
  });

  it("por años, una fila por año con enlace a los suyos", () => {
    const p = preguntas({
      ficha: { salida: "recuento", por_anio: true },
      respuesta: respuesta({
        cifras: [
          { anio: 2025, valor: 10, contratos: 10 },
          { anio: 2026, valor: 12, contratos: 12 },
        ],
      }),
    });
    verRespuesta(p);
    fireEvent.click(screen.getByRole("button", { name: "2026" }));
    expect(p.corregir).toHaveBeenCalledWith({ publicada_desde: "2026-01-01", publicada_hasta: "2026-12-31" });
  });

  it("sin importes que sumar no dice que no haya contratos, y lleva a los que cumplen", () => {
    const p = preguntas({
      ficha: { salida: "suma_presupuesto", ccaa: ["Madrid"] },
      respuesta: respuesta({
        cifras: [{ anio: null, valor: null, contratos: 0 }],
        avisos: [{ tipo: "presupuesto_no_declarado", n: 5, de: null }],
      }),
    });
    verRespuesta(p);
    expect(screen.getByRole("heading", { name: "No hay ningún contrato con el que calcularlo" })).toBeInTheDocument();
    expect(screen.queryByText(/Ningún contrato cumple/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver los contratos" }));
    expect(p.corregir).toHaveBeenCalledWith({ ccaa: ["Madrid"] });
  });

  it("un recuento a cero sí es que ninguno cumple", () => {
    verRespuesta(
      preguntas({
        ficha: { salida: "recuento" },
        respuesta: respuesta({ cifras: [{ anio: null, valor: 0, contratos: 0 }] }),
      }),
    );
    expect(screen.getByText("Ningún contrato cumple todo lo que pides")).toBeInTheDocument();
  });

  it("si a los apartados les falta un dato que la lista exige, no se ofrece abrir una lista vacía", () => {
    verRespuesta(
      preguntas({
        ficha: { salida: "recuento", sector: "defensa" },
        respuesta: respuesta({
          cifras: [{ anio: null, valor: 0, contratos: 0 }],
          avisos: [{ tipo: "organismos_sin_clasificar", n: 4, de: null }],
        }),
      }),
    );
    expect(screen.getByRole("heading", { name: "Ningún contrato confirmado" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ver los contratos" })).toBeNull();
  });

  it("un recuento a cero con contratos apartados lo dice y lleva a ellos", () => {
    const p = preguntas({
      ficha: { salida: "recuento", tecnologias: ["SAP"] },
      respuesta: respuesta({
        cifras: [{ anio: null, valor: 0, contratos: 0 }],
        avisos: [{ tipo: "tecnologia_posible", n: 9, de: null }],
      }),
    });
    verRespuesta(p);
    expect(screen.getByRole("heading", { name: "Ningún contrato confirmado" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver los contratos" }));
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"] });
  });
});
