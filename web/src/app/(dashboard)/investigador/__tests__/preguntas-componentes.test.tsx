/**
 * CU-23. La respuesta a una pregunta, en pantalla: qué filtros se aplicaron, qué es
 * seguro y qué no, y cómo se llega de una cifra a sus contratos.
 */

import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/hooks/use-meta-filters", () => ({
  useMetaFilters: () => ({ data: { procedimiento: [{ codigo: "1", etiqueta: "Abierto", descripcion: null }] } }),
}));
vi.mock("@/hooks/use-organization", () => ({ useRolActivo: () => "member" }));
vi.mock("@/hooks/use-pursuits", () => ({ useLicitacionesConPursuit: () => ({ data: new Map() }) }));
vi.mock("@/hooks/use-abrir-oportunidad", () => ({ useAbrirOportunidad: () => ({ abrir: vi.fn(), abriendo: false }) }));
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => <button type="button">Seguir</button> }));
const descargarBlob = vi.hoisted(() => vi.fn());
vi.mock("@/lib/export", async (original) => ({ ...(await original<typeof import("@/lib/export")>()), descargarBlob }));
const { avisar, fallar } = vi.hoisted(() => ({ avisar: vi.fn(), fallar: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: { warning: avisar, error: fallar } }));
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: ({ cita }: { cita: { documento_id: number; page_number: number } | null }): ReactNode =>
    cita && (
      <div role="dialog">
        documento {cita.documento_id}, página {cita.page_number}
      </div>
    ),
}));
// Lo que se dibuja de una respuesta lo prueba `dibujos.test.tsx`: aquí la respuesta va sin él, como si fallara.
const criba = vi.hoisted(() => ({ pasos: null as number[] | null }));
vi.mock("../_hooks/use-criba", () => ({
  useCriba: () => ({ criba: criba.pasos && { pasos: criba.pasos }, actual: true }),
}));
// Los contratos de una parte de la respuesta son otra petición.
const usePregunta = vi.hoisted(() => vi.fn());
vi.mock("../_hooks/use-preguntas", async (original) => ({
  ...(await original<typeof import("../_hooks/use-preguntas")>()),
  usePregunta,
}));

import { apiDoble } from "@/test/respuesta-api";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import { InvestigadorRespuesta } from "../_components/investigador-respuesta";
import { InvestigadorSearchBar } from "../_components/investigador-search-bar";
import type { Ficha } from "../_lib/ficha";
import { contrato, fichaLeida, preguntas, respuesta } from "./datos";

function verRespuesta(p: PreguntasInvestigador, onAlternar = vi.fn()) {
  render(<InvestigadorRespuesta preguntas={p} seleccion={[]} seleccionLlena={false} onAlternar={onAlternar} />);
}

function verCaja(p: PreguntasInvestigador, extra: Partial<Parameters<typeof InvestigadorSearchBar>[0]> = {}) {
  const props = {
    texto: "SAP en defensa",
    onTextoChange: vi.fn(),
    onSubmit: vi.fn(),
    busy: false,
    onNueva: vi.fn(),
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
const ordenar = (orden: string) =>
  fireEvent.change(screen.getByRole("combobox", { name: "Ordenar por" }), { target: { value: orden } });
/** El titular de la banda. */
const titular = () => texto(screen.getByRole("heading", { level: 2 })).trim();

beforeEach(() => {
  usePregunta.mockReturnValue({ respuesta: respuesta({ total: 1 }), contratos: [contrato()], error: null });
});
afterEach(() => {
  cleanup();
  descargarBlob.mockReset();
  avisar.mockReset();
  fallar.mockReset();
  usePregunta.mockReset();
  criba.pasos = null;
});

describe("la caja", () => {
  it("dice que la IA lee la frase y deja no usarla antes de enviar nada", () => {
    const p = preguntas({ respuesta: null, ficha: null });
    verCaja(p, { enBlanco: true });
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

  it("cada filtro dice con cuántos contratos deja, y el último es el total", () => {
    criba.pasos = [1204];
    const ficha: Ficha = { tecnologias: ["SAP"], baja_min: 20 };
    const conBaja = { ficha, respuesta: respuesta({ total: 3, ficha: fichaLeida(ficha) }) };
    verCaja(preguntas(conBaja));
    const quedan = (n: number) => expect.stringMatching(new RegExp(`^Quedan ?${n}$`));
    expect(screen.getByRole("button", { name: /SAP/ })).toHaveAccessibleDescription(quedan(1204));
    expect(screen.getByRole("button", { name: /Baja/ })).toHaveAccessibleDescription(quedan(3));
    cleanup();
    // Mientras llega otra respuesta, los números son de otros filtros.
    verCaja(preguntas({ ...conBaja, actualizando: true }));
    expect(screen.getByRole("button", { name: /Baja/ })).not.toHaveAccessibleDescription();
  });

  it("enseña qué organismos entraron por el ministerio", () => {
    verCaja(preguntas({ respuesta: respuesta({ organismos: ["INTA", "ISDEFE"] }) }));
    expect(screen.getByText("2 organismos incluidos")).toBeInTheDocument();
    expect(screen.getByText("ISDEFE")).toBeInTheDocument();
  });

  it("dice de qué frases parte y deja empezar otra, con el foco en la caja", () => {
    const p = preguntas({ anteriores: ["SAP en defensa", "¿y en Madrid?"] });
    const { onNueva } = verCaja(p);
    expect(screen.getByText("«SAP en defensa», «¿y en Madrid?»")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Nueva pregunta" }));
    expect(onNueva).toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "Busca o pregunta" })).toHaveFocus();
  });

  it("mientras lee no dice a qué sigue: aún no se sabe si es otra pregunta", () => {
    verCaja(preguntas({ anteriores: ["SAP en defensa"], leyendo: true }));
    expect(screen.queryByText("Sigue a")).toBeNull();
  });

  it("avisa de que el ámbito de la barra no acota las preguntas", () => {
    verCaja(preguntas(), { ambito: ["Madrid"] });
    expect(screen.getByText(/El ámbito de la barra no se aplica a las preguntas/)).toBeInTheDocument();
    expect(screen.queryByText(/Tu ámbito está aplicado/)).toBeNull();
  });

  it("si la IA no está, dice que se buscaron las palabras y deja reintentar", () => {
    const p = preguntas({ modo: "palabras", caida: "ia_no_disponible", respuesta: null, ficha: null });
    verCaja(p, { ambito: ["Madrid"] });
    expect(screen.getByText(/La IA no ha respondido/)).toBeInTheDocument();
    expect(screen.getByText("Tu ámbito está aplicado: Madrid.")).toBeInTheDocument();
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

  it("lo que no se publica se dice, y no se sustituye por una lista: buscar las palabras es cosa de quien pregunta", () => {
    const p = preguntas({ respuesta: respuesta({ salida: "sin_datos", motivo: "Los sueldos no se publican." }) });
    verRespuesta(p);
    expect(titular()).toBe("Eso no se publica");
    expect(screen.getByText("Los sueldos no se publican.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
    expect(p.comoPalabras).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Buscar como palabras" }));
    expect(p.comoPalabras).toHaveBeenCalled();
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
    expect(titular()).toBe("1 contrato.");
    expect(screen.getByRole("heading", { level: 3, name: "Contratos" })).toBeInTheDocument();
    const tarjeta = texto(screen.getByRole("article"));
    expect(tarjeta).toContain("80.000 € de 100.000 € de presupuesto");
    expect(tarjeta).toContain("Baja del 20%");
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
    expect(texto(screen.getByRole("article"))).toMatch(/Baja del 50%10\.?000 € → 5\.?000 €/);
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
    expect(titular()).toMatch(/^Ninguno lo cumple\.\s*Dos están en duda\.$/);
    const dudosos = screen.getByRole("region", { name: "2 dudosos" });
    expect(within(dudosos).getAllByRole("article")).toHaveLength(2);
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
    expect(titular()).toBe("Ninguno lo cumple.");
    expect(screen.getByRole("heading", { name: "Los más cercanos" })).toBeInTheDocument();
    cleanup();
    verRespuesta(
      preguntas({
        respuesta: respuesta({ total: 1, cercanos: [contrato()] }),
        contratos: [contrato({ baja_pct: 25 })],
      }),
    );
    expect(screen.queryByRole("heading", { name: "Los más cercanos" })).toBeNull();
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

  it("lo que no se ha tenido en cuenta se ve y se oye, también en un ranking", () => {
    const dicho = "No se ha tenido en cuenta si son pymes.";
    const sin_cubrir: ["pymes"] = ["pymes"];
    verRespuesta(preguntas({ respuesta: respuesta({ sin_cubrir, total: 1 }), contratos: [contrato()] }));
    expect(screen.getByText(dicho)).toBeInTheDocument();
    expect(screen.getAllByRole("status")[0]).toHaveTextContent(`Respuesta: 1 contrato. ${dicho}`);
    cleanup();
    verRespuesta(preguntas({ ficha: { salida: "ranking_empresas" }, respuesta: respuesta({ sin_cubrir }) }));
    expect(screen.getByText(dicho)).toBeInTheDocument();
  });

  it("de la pregunta sale una alerta, también sin resultados, y dice qué no guarda", () => {
    const ficha: Ficha = { tecnologias: ["SAP"], baja_min: 20 };
    for (const contratos of [[contrato()], []]) {
      verRespuesta(preguntas({ ficha, respuesta: respuesta({ total: contratos.length }), contratos }));
      expect(screen.getAllByRole("link", { name: "Crear alerta" })).toHaveLength(1);
      expect(screen.getByText(/^Una alerta avisa de licitaciones nuevas y no guarda «Baja/)).toBeInTheDocument();
      cleanup();
    }
    verRespuesta(preguntas({ ficha: { baja_min: 20 }, respuesta: respuesta({ total: 1 }), contratos: [contrato()] }));
    expect(screen.queryByRole("link", { name: "Crear alerta" })).toBeNull();
  });

  it("la tarifa se comprueba en la página del pliego", async () => {
    verRespuesta(
      preguntas({
        respuesta: respuesta({ total: 1 }),
        contratos: [contrato({ tarifa: { perfil: "Jefe de proyecto", eur_hora: 62.5, documento_id: 7, pagina: 12 } })],
      }),
    );
    expect(texto(screen.getByRole("article"))).toContain("62,50 €/horaJefe de proyecto");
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
    ordenar("importe");
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"], orden: "importe" });
    fireEvent.click(screen.getByRole("button", { name: "Mostrar más" }));
    expect(p.mostrarMas).toHaveBeenCalled();
  });

  it("ordenar por baja aparta las dudosas: solo se ofrece si ya se pregunta por la baja", () => {
    verRespuesta(preguntas({ respuesta: respuesta({ total: 30 }), contratos: [contrato()] }));
    expect(screen.queryByRole("option", { name: "Mayor baja" })).toBeNull();
    cleanup();
    verRespuesta(preguntas({ ficha: { baja_min: 20 }, respuesta: respuesta({ total: 30 }), contratos: [contrato()] }));
    expect(screen.getByRole("option", { name: "Mayor baja" })).toBeInTheDocument();
  });

  it("si el orden pedido deja la lista vacía, se puede volver al de antes", () => {
    const p = preguntas({
      ficha: { tecnologias: ["SAP"], orden: "baja" },
      respuesta: respuesta({ total_dudosos: 1, dudosos: [contrato({ dudas: ["iva_desconocido"] })] }),
    });
    verRespuesta(p);
    ordenar("recientes");
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"], orden: "recientes" });
  });

  it("si falla «Mostrar más», lo que había sigue y se puede reintentar", () => {
    const p = preguntas({ respuesta: respuesta({ total: 30 }), contratos: [contrato()], error: new Error("x") });
    verRespuesta(p);
    expect(titular()).toBe("30 contratos.");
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

  describe("el CSV", () => {
    const EXPORTAR = "POST /api/v1/investigador/exportar";
    const respondida: Ficha = { tecnologias: ["SAP"], baja_min: 20 };

    function exportar(total: number) {
      // La ficha ya corregida, con lo que se ve todavía de la anterior.
      const p = preguntas({
        ficha: { tecnologias: ["ORACLE"] },
        respuesta: respuesta({ ficha: fichaLeida(respondida), total, total_dudosos: 1 }),
        contratos: [contrato()],
      });
      verRespuesta(p);
      fireEvent.click(screen.getByRole("button", { name: "Exportar CSV" }));
    }

    it("lo compone la API con la ficha de lo que se ve, no solo con lo cargado", async () => {
      const api = apiDoble({ [EXPORTAR]: [200, "id_externo"] });
      exportar(300);
      expect(screen.getByRole("button", { name: "Preparando…" })).toBeDisabled();
      await waitFor(() => expect(descargarBlob).toHaveBeenCalledOnce());
      expect(descargarBlob.mock.calls[0][0]).toMatch(/^investigador_contratos_\d+\.csv$/);
      expect(api.llamadas(EXPORTAR).map((l) => l.cuerpo)).toEqual([respondida]);
      expect(await screen.findByRole("button", { name: "Exportar CSV" })).toBeEnabled();
      expect(avisar).not.toHaveBeenCalled();
    });

    it("dice cuándo no caben todos", async () => {
      apiDoble({ [EXPORTAR]: [200, "id_externo"] });
      exportar(12_000);
      await waitFor(() =>
        expect(avisar).toHaveBeenCalledWith(
          expect.stringMatching(/^El CSV lleva los 10\.000 primeros de 12\.001 contratos\./),
        ),
      );
    });

    it("si falla, lo dice y no descarga nada", async () => {
      apiDoble({ [EXPORTAR]: [429, { detail: "Tienes varias búsquedas en marcha." }] });
      exportar(2);
      await waitFor(() =>
        expect(fallar).toHaveBeenCalledWith("No se pudo exportar", {
          description: "Tienes varias búsquedas en marcha.",
        }),
      );
      expect(descargarBlob).not.toHaveBeenCalled();
    });
  });
});

describe("rankings y cifras", () => {
  const DOS = [
    { clave: "1", nombre: "ACME SL", contratos: 3, importe: 250000 },
    { clave: "2", nombre: "GLOBEX SA", contratos: 2, importe: 900000 },
  ];

  it("de cada empresa se ven sus contratos al lado, y se llega a ellos", () => {
    const p = preguntas({
      ficha: { tecnologias: ["SAP"], salida: "ranking_empresas" },
      respuesta: respuesta({
        ranking: DOS,
        resumen_ranking: {
          nombres: 2,
          con_nombre: 5,
          participaciones: 5,
          contratos: 7,
          primero_por_la_otra: DOS[1],
        },
      }),
    });
    verRespuesta(p);
    expect(titular()).toMatch(/^ACME gana más veces\.\s*GLOBEX, más dinero\.$/);
    expect(screen.getByText("De 7 contratos, 5 tienen ganador publicado.")).toBeInTheDocument();

    const fila = within(screen.getByRole("table")).getAllByRole("row")[2];
    expect(texto(fila)).toContain("900.000 €");
    fireEvent.click(within(fila).getByRole("button", { name: "GLOBEX SA" }));
    expect(within(fila).getByRole("button", { name: "GLOBEX SA" })).toHaveAttribute("aria-pressed", "true");
    // Sin cambiar la pregunta: es otra petición, que no vuelve a pasar por la IA.
    expect(usePregunta).toHaveBeenLastCalledWith({
      ficha: { tecnologias: ["SAP"], empresas: ["GLOBEX SA"], orden: "importe" },
    });
    const suyos = screen.getByRole("region", { name: "GLOBEX SA" });
    expect(within(suyos).getByRole("article")).toBeInTheDocument();
    expect(p.corregir).not.toHaveBeenCalled();
    fireEvent.click(within(suyos).getByRole("button", { name: "Ver los contratos" }));
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"], empresas: ["GLOBEX SA"] });
  });

  it("con un empate en cabeza no dice que gane nadie", () => {
    const empate = DOS.map((fila) => ({ ...fila, contratos: 3 }));
    verRespuesta(preguntas({ ficha: { salida: "ranking_empresas" }, respuesta: respuesta({ ranking: empate }) }));
    expect(titular()).toBe("Empresas con más contratos ganados.");
  });

  it("el ranking se ordena por importe sin volver a preguntar a la IA", () => {
    const p = preguntas({ ficha: { salida: "ranking_empresas" }, respuesta: respuesta({ ranking: DOS }) });
    verRespuesta(p);
    fireEvent.click(screen.getByRole("button", { name: "Por importe" }));
    expect(p.corregir).toHaveBeenCalledWith({ salida: "ranking_empresas", medida: "importe" });
  });

  it("si los contratos del elegido no llegan, la tabla sigue y se puede reintentar", () => {
    const refetch = vi.fn();
    usePregunta.mockReturnValue({ respuesta: null, contratos: [], error: new Error("x"), refetch });
    verRespuesta(preguntas({ ficha: { salida: "ranking_empresas" }, respuesta: respuesta({ ranking: DOS }) }));
    expect(screen.getByRole("table")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("una cifra dice con cuántos contratos se calculó y lleva a ellos", () => {
    const p = preguntas({
      ficha: { salida: "baja_media" },
      respuesta: respuesta({ cifras: [{ anio: null, valor: 18.25, contratos: 40 }] }),
    });
    verRespuesta(p);
    expect(titular()).toMatch(/^Baja media del 18,[23] ?%\s*en 40 contratos\.$/);
    expect(screen.getByText("Baja media")).toBeInTheDocument();
    expect(screen.getByText(/^18,[23]/)).toBeInTheDocument();
    expect(screen.getByText("De 40 contratos")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver los contratos" }));
    expect(p.corregir).toHaveBeenCalledWith({ baja_min: -100 });
  });

  it.each([
    ["media_adjudicado", 526619, /^526,6 mil € de media\s*en 178 contratos\.$/, { adjudicado_min: 0.01 }],
    ["media_ofertas", 4.26, /^4,3 ofertas de media\s*en 178 contratos\.$/, { ofertas_min: 1 }],
  ] as const)("una media se dice con su base: %s", (salida, valor, dicho, detras) => {
    const p = preguntas({
      ficha: { salida },
      respuesta: respuesta({ cifras: [{ anio: null, valor, contratos: 178 }] }),
    });
    verRespuesta(p);
    expect(titular()).toMatch(dicho);
    fireEvent.click(screen.getByRole("button", { name: "Ver los contratos" }));
    expect(p.corregir).toHaveBeenCalledWith(detras);
  });

  it("dice qué más sale al abrir una fila del ranking", () => {
    const ranking = [{ clave: "1", nombre: "Ministerio de Defensa", contratos: 3, importe: null }];
    verRespuesta(preguntas({ ficha: { salida: "ranking_organos" }, respuesta: respuesta({ ranking }) }));
    expect(screen.getByText(/Salen también los contratos de los organismos que dependen de él/)).toBeInTheDocument();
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
    expect(titular()).toMatch(/^No hay ningún contrato\s*con el que calcularlo\.$/);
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
    expect(titular()).toBe("Ningún contrato cumple todo lo que pides.");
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
    expect(titular()).toBe("Ningún contrato confirmado.");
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
    expect(titular()).toBe("Ningún contrato confirmado.");
    fireEvent.click(screen.getByRole("button", { name: "Ver los contratos" }));
    expect(p.corregir).toHaveBeenCalledWith({ tecnologias: ["SAP"] });
  });
});
