/**
 * Las piezas de pantalla del Investigador, cada una con sus props.
 *
 * El estado lo prueba `use-investigador.test.tsx`; aquí se fija lo que cada
 * pieza enseña y lo que deja de enseñar: la tarjeta dice el estado, el plazo y
 * por qué salió el resultado —y ya no un porcentaje—, la caja declara lo que
 * entendió de la frase, y la barra del asistente dice sobre qué preguntará y lo
 * abre. La conversación —el hilo, la caja de seguimiento, Detener, «Nueva
 * conversación»— es la del asistente único y se prueba en
 * `components/asistente/__tests__/asistente-panel.test.tsx`.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { DEFAULT_CONFIG } from "../_lib/config-storage";
import type { ChipFiltro } from "../_lib/interpretacion";
import type { SearchResult } from "../_lib/types";

vi.mock("react-markdown", () => ({ default: ({ children }: { children: string }) => <p>{children}</p> }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));
const descargarBlob = vi.hoisted(() => vi.fn());
// El CSV se compone con el `csvBlob` de verdad; solo la descarga es un doble.
vi.mock("@/lib/export", async (original) => ({ ...(await original<typeof import("@/lib/export")>()), descargarBlob }));
// Seguir y abrir oportunidad tienen sus propios tests: aquí se fija que la
// tarjeta los ofrece, y sobre qué expediente.
const { conOportunidad, abrirOportunidad } = vi.hoisted(() => ({
  conOportunidad: new Map<string, number>(),
  abrirOportunidad: vi.fn(),
}));
vi.mock("@/hooks/use-pursuits", () => ({ useLicitacionesConPursuit: () => ({ data: conOportunidad }) }));
vi.mock("@/hooks/use-abrir-oportunidad", () => ({
  useAbrirOportunidad: (id: string) => ({ abrir: () => abrirOportunidad(id), abriendo: false }),
}));
vi.mock("@/components/seguir-boton", () => ({
  SeguirBoton: ({ targetType, targetId }: { targetType: string; targetId: string }) => (
    <button type="button" data-objetivo={`${targetType}:${targetId}`}>
      Seguir
    </button>
  ),
}));

import { InvestigadorAsistente } from "../_components/investigador-asistente";
import { InvestigadorConfigPanel } from "../_components/investigador-config-panel";
import { ConsultasDeEjemplo } from "../_components/investigador-empty";
import { InvestigadorResultCard } from "../_components/investigador-result-card";
import { InvestigadorResults } from "../_components/investigador-results";
import { InvestigadorSearchBar } from "../_components/investigador-search-bar";

function resultado(extra: Partial<SearchResult> = {}): SearchResult {
  return {
    id_externo: "EXP 1/2026",
    titulo: "Mantenimiento de licencias SAP",
    organo_contratacion: "Ayuntamiento de Sevilla",
    importe: 800000,
    descripcion: "Renovación de licencias.",
    url: "https://contrataciondelestado.es/exp-1",
    fecha_publicacion: "2026-03-10",
    fecha_limite: "2099-11-12",
    ccaa: "Andalucía",
    estado: "PUB",
    tecnologia: "ERP, SAP",
    score: 1,
    coincide_en: ["anuncio"],
    terminos_ausentes: [],
    titulo_tramos: [
      { texto: "Mantenimiento de ", resaltado: false },
      { texto: "licencias", resaltado: true },
      { texto: " SAP", resaltado: false },
    ],
    extracto: [
      { texto: "Renovación de ", resaltado: false },
      { texto: "licencias", resaltado: true },
    ],
    pasaje: null,
    ...extra,
  };
}

afterEach(cleanup);

describe("InvestigadorResultCard", () => {
  const props = { marcado: false, sinHueco: false, onAlternar: vi.fn() };

  it("enseña lo que decide el clic: estado, plazo, comunidad, importe y órgano", () => {
    render(<InvestigadorResultCard result={resultado()} {...props} />);

    expect(screen.getByLabelText("Estado: Publicada")).toBeInTheDocument();
    expect(screen.getByText("Plazo hasta el 12 nov 2099")).toBeInTheDocument();
    expect(screen.getByText("Andalucía")).toBeInTheDocument();
    expect(screen.getByText("Ayuntamiento de Sevilla")).toBeInTheDocument();
    expect(screen.getByText(/800\.000/)).toBeInTheDocument();
    expect(screen.getByText("Publicada el 10 mar 2026")).toBeInTheDocument();
    expect(screen.getByText("ERP")).toBeInTheDocument();
    expect(screen.getByText("SAP")).toBeInTheDocument();
  });

  it("el título enlaza a la ficha con el id codificado y marca lo que casa", () => {
    render(<InvestigadorResultCard result={resultado()} {...props} />);

    const enlace = screen.getByRole("link", { name: "Mantenimiento de licencias SAP" });
    expect(enlace).toHaveAttribute("href", "/detalle?lic=EXP%201%2F2026");
    expect(within(enlace).getByText("licencias").tagName).toBe("MARK");
  });

  it("no enseña un porcentaje de relevancia", () => {
    render(<InvestigadorResultCard result={resultado({ score: 0.2 })} {...props} />);

    expect(screen.queryByText(/%/)).toBeNull();
    expect(screen.queryByText(/^(Alta|Media|Baja)$/)).toBeNull();
  });

  it("calla un extracto que solo repite el título, y lo enseña si detrás casa algo", () => {
    const eco = { texto: "Mantenimiento de licencias SAP", resaltado: false };
    const { container, rerender } = render(
      <InvestigadorResultCard result={resultado({ extracto: [eco] })} {...props} />,
    );
    const veces = () => container.textContent!.split("Mantenimiento de licencias SAP").length - 1;
    expect(veces()).toBe(1);

    const casa = { texto: " y su soporte", resaltado: true };
    rerender(<InvestigadorResultCard result={resultado({ extracto: [eco, casa] })} {...props} />);
    expect(veces()).toBe(2);
    expect(screen.getByText("y su soporte")).toBeInTheDocument();
  });

  it("dice qué términos le faltan", () => {
    render(<InvestigadorResultCard result={resultado({ terminos_ausentes: ["temeraria", "baja"] })} {...props} />);

    expect(screen.getByText("Falta: «temeraria», «baja»")).toBeInTheDocument();
  });

  it("enseña el pasaje del pliego con su documento y su página", () => {
    render(
      <InvestigadorResultCard
        result={resultado({
          coincide_en: ["pliego"],
          extracto: [],
          pasaje: {
            documento_id: 7,
            tipo: "legal",
            filename: "PCAP.pdf",
            page_number: 14,
            tramos: [
              { texto: "se considerará ", resaltado: false },
              { texto: "baja temeraria", resaltado: true },
            ],
          },
        })}
        {...props}
      />,
    );

    expect(screen.getByText("Pliego administrativo · PCAP.pdf · p. 14")).toBeInTheDocument();
    expect(screen.getByText("baja temeraria").tagName).toBe("MARK");
    expect(screen.getByText("Coincide en el pliego")).toBeInTheDocument();
  });

  it("un pasaje sin clase conocida ni página se nombra igual", () => {
    render(
      <InvestigadorResultCard
        result={resultado({
          coincide_en: ["anuncio", "pliego"],
          pasaje: {
            documento_id: null,
            tipo: null,
            filename: null,
            page_number: null,
            tramos: [{ texto: "fragmento", resaltado: true }],
          },
        })}
        {...props}
      />,
    );

    expect(screen.getByText("Pliego")).toBeInTheDocument();
    // Casa también en el anuncio: no hace falta avisar de que es solo el pliego.
    expect(screen.queryByText("Coincide en el pliego")).toBeNull();
  });

  it("sin datos no inventa nada", () => {
    render(
      <InvestigadorResultCard
        result={resultado({
          titulo: null,
          titulo_tramos: [],
          organo_contratacion: null,
          importe: null,
          fecha_limite: null,
          fecha_publicacion: null,
          ccaa: null,
          estado: null,
          tecnologia: null,
          url: null,
          extracto: [],
        })}
        {...props}
      />,
    );

    expect(screen.getByRole("link", { name: "Sin título" })).toBeInTheDocument();
    expect(screen.queryByText(/Plazo/)).toBeNull();
    expect(screen.queryByText(/Publicada el/)).toBeNull();
    expect(screen.queryByRole("link", { name: /Ver en la fuente/ })).toBeNull();
  });

  it("un plazo vencido se dice como cerrado", () => {
    render(<InvestigadorResultCard result={resultado({ fecha_limite: "2020-01-15" })} {...props} />);

    expect(screen.getByText("Plazo cerrado el 15 ene 2020")).toBeInTheDocument();
  });

  it("«Ver en la fuente» abre el anuncio original en otra pestaña", () => {
    render(<InvestigadorResultCard result={resultado()} {...props} />);

    const fuente = screen.getByRole("link", { name: /Ver en la fuente/ });
    expect(fuente).toHaveAttribute("href", "https://contrataciondelestado.es/exp-1");
    expect(fuente).toHaveAttribute("target", "_blank");
    expect(fuente).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("se marca y se desmarca para el asistente", () => {
    const onAlternar = vi.fn();
    const r = resultado();
    const { rerender } = render(
      <InvestigadorResultCard result={r} marcado={false} sinHueco={false} onAlternar={onAlternar} />,
    );

    const boton = screen.getByRole("button", { name: /Preguntar por este/ });
    expect(boton).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(boton);
    expect(onAlternar).toHaveBeenCalledWith(r);

    rerender(<InvestigadorResultCard result={r} marcado sinHueco={false} onAlternar={onAlternar} />);
    expect(screen.getByRole("button", { name: /Quitar del asistente/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("con tres ya marcados, el cuarto no cabe y dice por qué, también con teclado", () => {
    const onAlternar = vi.fn();
    render(<InvestigadorResultCard result={resultado()} marcado={false} sinHueco onAlternar={onAlternar} />);

    const boton = screen.getByRole("button", { name: /Preguntar por este/ });
    // Enfocable: un `disabled` no recibía foco y el motivo no se oía nunca.
    expect(boton).toBeEnabled();
    expect(boton).toHaveAttribute("aria-disabled", "true");
    expect(boton).toHaveAccessibleDescription(expect.stringContaining("tres expedientes"));
    fireEvent.click(boton);
    expect(onAlternar).not.toHaveBeenCalled();
  });

  it("se sigue y se abre su oportunidad sin salir de la lista", () => {
    render(<InvestigadorResultCard result={resultado()} {...props} />);

    expect(screen.getByRole("button", { name: "Seguir" })).toHaveAttribute("data-objetivo", "licitacion:EXP 1/2026");
    fireEvent.click(screen.getByRole("button", { name: "Abrir oportunidad" }));
    expect(abrirOportunidad).toHaveBeenCalledWith("EXP 1/2026");
  });

  it("si ya tiene oportunidad, lleva a ella en vez de ofrecer crearla", () => {
    conOportunidad.set("EXP 1/2026", 12);
    render(<InvestigadorResultCard result={resultado()} {...props} />);

    expect(screen.getByRole("link", { name: "Ver oportunidad" })).toHaveAttribute("href", "/oportunidades/12");
    expect(screen.queryByRole("button", { name: "Abrir oportunidad" })).toBeNull();
    conOportunidad.clear();
  });

  it("lo que solo trae la búsqueda por significado lo dice, con su fragmento", () => {
    render(
      <InvestigadorResultCard
        result={resultado({
          coincide_en: ["significado"],
          titulo_tramos: [],
          extracto: [],
          pasaje: {
            documento_id: null,
            tipo: null,
            filename: null,
            page_number: null,
            tramos: [{ texto: "Soporte evolutivo del ERP", resaltado: false }],
          },
        })}
        {...props}
      />,
    );

    expect(screen.getByText("Parecido por significado")).toBeInTheDocument();
    expect(screen.getByText("Fragmento parecido del pliego")).toBeInTheDocument();
    expect(screen.getByText("Soporte evolutivo del ERP")).toBeInTheDocument();
  });

  it("lo que casa por texto y además se parece lo dice sin esconder lo primero", () => {
    render(<InvestigadorResultCard result={resultado({ coincide_en: ["pliego", "significado"] })} {...props} />);

    expect(screen.getByText("Coincide en el pliego")).toBeInTheDocument();
    expect(screen.getByText("También por significado")).toBeInTheDocument();
  });
});

describe("InvestigadorResults", () => {
  const base = {
    total: null,
    interpretacion: null,
    source: "fts",
    orden: "relevancia" as const,
    onOrdenar: vi.fn(),
    alerta: { href: "/mi-watchlist?prefill=%7B%22q%22%3A%22sap%22%7D", sinGuardar: [] as string[] },
    hayFiltrosEntendidos: false,
    hayAmbito: false,
    onBuscarTalCual: vi.fn(),
    onBuscarSinAmbito: vi.fn(),
    seleccion: [],
    seleccionLlena: false,
    onAlternar: vi.fn(),
  };

  it("cuenta los resultados y nombra el camino por el que llegaron", () => {
    render(<InvestigadorResults {...base} results={[resultado(), resultado({ id_externo: "B" })]} />);

    expect(screen.getByRole("heading", { name: "2 resultados" })).toBeInTheDocument();
    expect(screen.getByText("Por texto")).toBeInTheDocument();
    expect(screen.getByText(/dentro de los pliegos/)).toBeInTheDocument();
  });

  it("uno solo va en singular", () => {
    render(<InvestigadorResults {...base} results={[resultado()]} />);

    expect(screen.getByRole("heading", { name: "1 resultado" })).toBeInTheDocument();
  });

  it("«Crear alerta» lleva la búsqueda a Mi Watchlist", () => {
    render(<InvestigadorResults {...base} results={[resultado()]} />);

    expect(screen.getByRole("link", { name: /Crear alerta/ })).toHaveAttribute("href", base.alerta.href);
    expect(screen.queryByText(/Una alerta no guarda/)).toBeNull();
  });

  it("dice qué filtros no se lleva la alerta antes de crearla", () => {
    const alerta = { ...base.alerta, sinGuardar: ["Sevilla o Cádiz", "Negociado o Abierto"] };
    render(<InvestigadorResults {...base} results={[resultado()]} alerta={alerta} />);

    expect(screen.getByText(/Una alerta no guarda «Sevilla o Cádiz», «Negociado o Abierto»/)).toBeInTheDocument();
  });

  it("con el total contado dice cuántos hay, no cuántos caben", () => {
    render(
      <InvestigadorResults {...base} total={1396} hayMas results={[resultado(), resultado({ id_externo: "B" })]} />,
    );

    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("1396 anuncios con lo que buscas");
    expect(screen.getByText("Se muestran los 2 primeros")).toBeInTheDocument();
  });

  it("separa lo que tiene todas tus palabras de lo que solo tiene una parte", () => {
    render(
      <InvestigadorResults
        {...base}
        results={[
          resultado({ id_externo: "A" }),
          resultado({ id_externo: "P", coincide_en: ["pliego"] }),
          resultado({ id_externo: "S", coincide_en: ["significado"] }),
          resultado({ id_externo: "F", terminos_ausentes: ["hospital"] }),
        ]}
      />,
    );

    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Con todas tus palabras",
      "Parecidos por significado",
      "Solo con parte de tus palabras",
    ]);
    // Los títulos de las tarjetas cuelgan del grupo.
    expect(screen.getAllByRole("heading", { level: 4 })).toHaveLength(4);
  });

  it("con un solo grupo no pone rótulos", () => {
    render(<InvestigadorResults {...base} results={[resultado(), resultado({ id_externo: "B" })]} />);

    expect(screen.queryByText("Con todas tus palabras")).toBeNull();
    expect(screen.getAllByRole("heading", { level: 3 })).toHaveLength(2);
  });

  it("se reordena desde la lista", () => {
    const onOrdenar = vi.fn();
    render(
      <InvestigadorResults {...base} results={[resultado(), resultado({ id_externo: "B" })]} onOrdenar={onOrdenar} />,
    );
    const grupo = within(screen.getByRole("group", { name: "Ordenar por" }));

    expect(grupo.getByRole("button", { name: "Relevancia" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(grupo.getByRole("button", { name: "Cierran antes" }));
    expect(onOrdenar).toHaveBeenCalledWith("plazo");
  });

  it("sin palabras no ofrece relevancia, y la coincidencia literal no se ordena", () => {
    const dos = [resultado(), resultado({ id_externo: "B" })];
    const { rerender } = render(<InvestigadorResults {...base} source="filtros" results={dos} />);
    expect(screen.queryByRole("button", { name: "Relevancia" })).toBeNull();
    expect(screen.getByRole("button", { name: "Más recientes" })).toHaveAttribute("aria-pressed", "true");

    rerender(<InvestigadorResults {...base} source="like" results={dos} />);
    expect(screen.queryByRole("group", { name: "Ordenar por" })).toBeNull();
  });

  it("exporta lo que hay en pantalla", async () => {
    descargarBlob.mockClear();
    render(<InvestigadorResults {...base} results={[resultado()]} />);

    fireEvent.click(screen.getByRole("button", { name: /Exportar CSV/ }));

    // El código del CSV llega al pedirlo, no con la pantalla.
    await waitFor(() => expect(descargarBlob).toHaveBeenCalledTimes(1));
    const csv: string = await descargarBlob.mock.calls[0][1].text();
    const filas = csv.split("\n").slice(1);
    expect(filas).toHaveLength(1);
    expect(filas[0]).toMatch(/^"EXP 1\/2026";"Mantenimiento de licencias SAP";.*;"fts"$/);
  });

  it("marca en la lista los resultados que ya son del asistente, y cierra el cupo al resto", () => {
    render(
      <InvestigadorResults
        {...base}
        results={[resultado(), resultado({ id_externo: "B", titulo_tramos: [], titulo: "Otro" })]}
        seleccion={[{ id: "EXP 1/2026", titulo: "Mantenimiento" }]}
        seleccionLlena
      />,
    );

    expect(screen.getByRole("button", { name: /Quitar del asistente/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Preguntar por este/ })).toHaveAttribute("aria-disabled", "true");
  });

  it("con más resultados de los que enseña, ofrece la siguiente tanda", () => {
    const onMostrarMas = vi.fn();
    render(<InvestigadorResults {...base} results={[resultado()]} hayMas onMostrarMas={onMostrarMas} />);

    expect(screen.getByRole("heading", { name: /Los primeros 1 resultado/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mostrar más resultados" }));
    expect(onMostrarMas).toHaveBeenCalledTimes(1);
  });

  it("mientras llega la siguiente tanda, el botón lo dice y no se repite", () => {
    render(<InvestigadorResults {...base} results={[resultado()]} hayMas onMostrarMas={vi.fn()} cargandoMas />);

    expect(screen.getByRole("button", { name: "Cargando…" })).toBeDisabled();
  });

  it("en el tope, pide afinar en vez de ofrecer más", () => {
    render(<InvestigadorResults {...base} results={[resultado()]} hayMas onMostrarMas={null} />);

    expect(screen.queryByRole("button", { name: "Mostrar más resultados" })).toBeNull();
    expect(screen.getByText(/afina la búsqueda/)).toBeInTheDocument();
  });

  it("el recuento se anuncia al llegar", () => {
    render(<InvestigadorResults {...base} results={[resultado()]} />);

    expect(screen.getByRole("heading", { name: "1 resultado" })).toHaveAttribute("aria-live", "polite");
  });

  it("sin resultados no ofrece exportar y sugiere otras palabras", () => {
    render(<InvestigadorResults {...base} results={[]} />);

    expect(screen.getByText("Sin resultados")).toBeInTheDocument();
    expect(screen.getByText(/basta con que aparezca alguna/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Exportar CSV/ })).toBeNull();
  });

  it("sin resultados con el ámbito puesto, ofrece buscar sin él", () => {
    const onBuscarSinAmbito = vi.fn();
    render(<InvestigadorResults {...base} results={[]} hayAmbito onBuscarSinAmbito={onBuscarSinAmbito} />);

    expect(screen.getByText(/El ámbito puede estar dejándolo todo fuera/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Buscar sin el ámbito" }));
    expect(onBuscarSinAmbito).toHaveBeenCalledTimes(1);
  });

  it("sin resultados con filtros entendidos, ofrece buscar el texto tal cual", () => {
    const onBuscarTalCual = vi.fn();
    render(<InvestigadorResults {...base} results={[]} hayFiltrosEntendidos onBuscarTalCual={onBuscarTalCual} />);

    fireEvent.click(screen.getByRole("button", { name: "Buscar el texto tal cual" }));

    expect(onBuscarTalCual).toHaveBeenCalledTimes(1);
  });
});

describe("InvestigadorSearchBar", () => {
  const base = {
    texto: "",
    onTextoChange: vi.fn(),
    onSubmit: vi.fn(),
    busy: false,
    history: [] as string[],
    ambito: [] as string[],
    ambitoAplicado: true,
    onAmbitoAplicadoChange: vi.fn(),
    entendido: [] as ChipFiltro[],
    onQuitarFiltro: vi.fn(),
    hayQuitados: false,
    talCual: false,
    onBuscarTalCual: vi.fn(),
    onLeerFrase: vi.fn(),
  };
  const ANDALUCIA: ChipFiltro = { filtro: "lugar", texto: "Andalucía" };
  const EN_PLAZO: ChipFiltro = { filtro: "en_plazo", texto: "En plazo" };

  it("es una sola caja, sin selector de modo", () => {
    render(<InvestigadorSearchBar {...base} />);

    expect(screen.getByRole("search")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Busca o pregunta" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Modo" })).toBeNull();
  });

  it("sin texto no se puede buscar; con texto, Enter busca", () => {
    const onSubmit = vi.fn();
    const { rerender } = render(<InvestigadorSearchBar {...base} onSubmit={onSubmit} />);
    expect(screen.getByRole("button", { name: "Buscar" })).toBeDisabled();

    rerender(<InvestigadorSearchBar {...base} texto="licencias sap" onSubmit={onSubmit} />);
    fireEvent.submit(screen.getByRole("search"));

    expect(onSubmit).toHaveBeenCalledWith();
  });

  it("escribir avisa del texto nuevo", () => {
    const onTextoChange = vi.fn();
    render(<InvestigadorSearchBar {...base} onTextoChange={onTextoChange} />);

    fireEvent.change(screen.getByRole("textbox", { name: "Busca o pregunta" }), { target: { value: "sap" } });

    expect(onTextoChange).toHaveBeenCalledWith("sap");
  });

  it("mientras llega la respuesta, el botón lo dice y no se pulsa", () => {
    render(<InvestigadorSearchBar {...base} texto="sap" busy />);

    expect(screen.getByRole("button", { name: "Buscando…" })).toBeDisabled();
  });

  it("una búsqueda reciente se repite con un clic", () => {
    const onSubmit = vi.fn();
    render(<InvestigadorSearchBar {...base} history={["licencias sap", "oracle"]} onSubmit={onSubmit} />);

    fireEvent.click(within(screen.getByRole("group", { name: "Búsquedas recientes" })).getByText("oracle"));

    expect(onSubmit).toHaveBeenCalledWith("oracle");
  });

  it("enseña el ámbito aplicado y lo entendido de la frase, por separado", () => {
    render(<InvestigadorSearchBar {...base} ambito={["Madrid"]} entendido={[ANDALUCIA, EN_PLAZO]} />);

    expect(screen.getByText("Ámbito aplicado")).toBeInTheDocument();
    expect(screen.getByText("Madrid")).toBeInTheDocument();
    expect(screen.getByText("Entendido de tu frase")).toBeInTheDocument();
    expect(screen.getByText("En plazo")).toBeInTheDocument();
    // Un tercio de lo abierto no publica fecha límite: se dice que queda fuera.
    expect(screen.getByText(/deja fuera lo que no publica su fecha límite/)).toBeInTheDocument();
  });

  it("cada filtro entendido se quita por separado", () => {
    const onQuitarFiltro = vi.fn();
    render(<InvestigadorSearchBar {...base} entendido={[ANDALUCIA, EN_PLAZO]} onQuitarFiltro={onQuitarFiltro} />);

    fireEvent.click(screen.getByRole("button", { name: "Quitar el filtro «Andalucía»" }));

    expect(onQuitarFiltro).toHaveBeenCalledTimes(1);
    expect(onQuitarFiltro).toHaveBeenCalledWith("lugar");
  });

  it("lo quitado se recupera, también si ya no queda ningún filtro", () => {
    const onLeerFrase = vi.fn();
    render(<InvestigadorSearchBar {...base} hayQuitados onLeerFrase={onLeerFrase} />);

    fireEvent.click(screen.getByRole("button", { name: "Recuperar los quitados" }));

    expect(onLeerFrase).toHaveBeenCalledTimes(1);
  });

  it("el ámbito se deja de aplicar y se vuelve a aplicar desde su línea", () => {
    const onAmbitoAplicadoChange = vi.fn();
    const props = { ...base, ambito: ["Madrid"], onAmbitoAplicadoChange };
    const { rerender } = render(<InvestigadorSearchBar {...props} avisoAmbito="Manda el ámbito." />);
    expect(screen.getByText("Manda el ámbito.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Buscar sin el ámbito" }));
    expect(onAmbitoAplicadoChange).toHaveBeenLastCalledWith(false);

    rerender(<InvestigadorSearchBar {...props} ambitoAplicado={false} />);
    // La barra lo sigue enseñando puesto: aquí se dice que no acota.
    expect(screen.getByText("Ámbito sin aplicar")).toBeInTheDocument();
    expect(screen.queryByText("Madrid")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Aplicarlo" }));
    expect(onAmbitoAplicadoChange).toHaveBeenLastCalledWith(true);
  });

  it("dice con qué palabras se buscó si no son las escritas", () => {
    render(<InvestigadorSearchBar {...base} buscadoComo="mantenimiento sap" />);

    expect(screen.getByText("Se buscó «mantenimiento sap»")).toBeInTheDocument();
    // Sin filtros leídos no hay nada que «tal cual» deshaga.
    expect(screen.queryByRole("button", { name: "Buscar el texto tal cual" })).toBeNull();
  });

  it("no deja escribir más de lo que la búsqueda admite", () => {
    render(<InvestigadorSearchBar {...base} />);

    expect(screen.getByRole("textbox", { name: "Busca o pregunta" })).toHaveAttribute("maxLength", "500");
  });

  it("lo entendido se puede deshacer, y volver a pedir", () => {
    const onBuscarTalCual = vi.fn();
    const onLeerFrase = vi.fn();
    const { rerender } = render(
      <InvestigadorSearchBar {...base} entendido={[ANDALUCIA]} onBuscarTalCual={onBuscarTalCual} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Buscar el texto tal cual" }));
    expect(onBuscarTalCual).toHaveBeenCalledTimes(1);

    rerender(<InvestigadorSearchBar {...base} talCual onLeerFrase={onLeerFrase} />);
    expect(screen.getByText(/sin leer filtros en la frase/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Volver a leerlos" }));
    expect(onLeerFrase).toHaveBeenCalledTimes(1);
  });
});

describe("InvestigadorConfigPanel", () => {
  const base = { config: DEFAULT_CONFIG, onChange: vi.fn(), models: ["modelo-a"] };

  // El cuerpo llega en un chunk aparte al desplegarse: se espera con `findBy*`.
  it("arranca plegado y se abre con su botón", async () => {
    render(<InvestigadorConfigPanel {...base} fusionDisponible={false} />);
    const boton = screen.getByRole("button", { name: "Opciones avanzadas" });
    expect(boton).toHaveAttribute("aria-expanded", "false");
    expect(boton).toHaveAttribute("aria-controls");
    expect(document.getElementById(boton.getAttribute("aria-controls") ?? "")).not.toBeNull();
    expect(screen.queryByText("Resultados")).toBeNull();

    fireEvent.click(boton);

    expect(boton).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("Resultados")).toBeVisible();
  });

  it("«Tipo de coincidencia» no se ofrece si no gobierna nada", async () => {
    render(<InvestigadorConfigPanel {...base} fusionDisponible={false} />);
    fireEvent.click(screen.getByRole("button", { name: "Opciones avanzadas" }));
    await screen.findByText("Resultados");

    expect(screen.queryByText("Tipo de coincidencia")).toBeNull();
    expect(screen.queryByText("Por significado")).toBeNull();
  });

  it("y sí cuando la búsqueda combina significado y texto", async () => {
    render(<InvestigadorConfigPanel {...base} fusionDisponible />);
    fireEvent.click(screen.getByRole("button", { name: "Opciones avanzadas" }));

    expect(await screen.findByText("Tipo de coincidencia")).toBeInTheDocument();
    expect(screen.getByText("Solo palabras")).toBeInTheDocument();
  });

  it("arrastrar «Resultados» no aplica nada hasta soltar", async () => {
    const onChange = vi.fn();
    render(<InvestigadorConfigPanel {...base} onChange={onChange} fusionDisponible={false} />);
    fireEvent.click(screen.getByRole("button", { name: "Opciones avanzadas" }));
    const deslizador = await screen.findByRole("slider", { name: "Resultados" });
    // El puntero lo atiende la raíz del deslizador. jsdom no maqueta: sin un
    // ancho, cualquier posición daría el mismo valor.
    const raiz = deslizador.parentElement!.closest<HTMLElement>("[data-orientation]")!;
    vi.spyOn(raiz, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 490, 10));
    vi.spyOn(raiz, "setPointerCapture").mockImplementation(() => {});
    vi.spyOn(raiz, "releasePointerCapture").mockImplementation(() => {});
    vi.spyOn(raiz, "hasPointerCapture").mockReturnValue(true);

    fireEvent.pointerDown(raiz, { clientX: 100, pointerId: 1 });
    fireEvent.pointerMove(raiz, { clientX: 200, pointerId: 1 });
    fireEvent.pointerMove(raiz, { clientX: 300, pointerId: 1 });
    expect(deslizador).toHaveAttribute("aria-valuenow", "31");
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.pointerUp(raiz, { clientX: 300, pointerId: 1 });
    expect(onChange.mock.calls).toEqual([[{ topK: 31 }]]);
  });

  it("con el teclado, cada flecha en «Resultados» se aplica una vez", async () => {
    const onChange = vi.fn();
    render(<InvestigadorConfigPanel {...base} onChange={onChange} fusionDisponible={false} />);
    fireEvent.click(screen.getByRole("button", { name: "Opciones avanzadas" }));

    fireEvent.keyDown(await screen.findByRole("slider", { name: "Resultados" }), { key: "ArrowRight" });

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith({ topK: DEFAULT_CONFIG.topK + 1 });
    expect(screen.getByText(String(DEFAULT_CONFIG.topK + 1))).toBeInTheDocument();
  });

  it("comparte su línea con lo que se le ponga a la izquierda", () => {
    render(
      <InvestigadorConfigPanel {...base} fusionDisponible={false}>
        <p>Asistente</p>
      </InvestigadorConfigPanel>,
    );

    expect(screen.getByText("Asistente").parentElement).toContainElement(
      screen.getByRole("button", { name: "Opciones avanzadas" }),
    );
  });
});

describe("InvestigadorAsistente", () => {
  const base = {
    consulta: "licencias sap",
    filtros: {},
    seleccion: [],
    onPreguntar: vi.fn(),
    onQuitar: vi.fn(),
    onAbrir: vi.fn(),
  };

  it("sin marcar, responde sobre todas lo que se buscó, en una conversación nueva", () => {
    const onPreguntar = vi.fn();
    render(<InvestigadorAsistente {...base} onPreguntar={onPreguntar} />);

    expect(screen.getByText("todas las licitaciones")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Responder «licencias sap»" }));

    expect(onPreguntar).toHaveBeenCalledWith("licencias sap", { nueva: true });
  });

  it("con el ámbito aplicado dice que responde sobre él, no sobre todas", () => {
    render(<InvestigadorAsistente {...base} filtros={{ tecnologia: ["SAP"] }} />);

    expect(screen.getByText("las licitaciones de tu ámbito")).toBeInTheDocument();
  });

  it("siempre se puede volver al asistente, con la conversación donde estaba", () => {
    const onAbrir = vi.fn();
    render(<InvestigadorAsistente {...base} onAbrir={onAbrir} />);

    fireEvent.click(screen.getByRole("button", { name: "Abrir el asistente" }));

    expect(onAbrir).toHaveBeenCalledTimes(1);
  });

  it("con resultados marcados dice sobre cuáles responde, y se quitan desde ahí", () => {
    const onQuitar = vi.fn();
    const onAbrir = vi.fn();
    render(
      <InvestigadorAsistente
        {...base}
        seleccion={[{ id: "A", titulo: "Mantenimiento de licencias SAP" }]}
        onQuitar={onQuitar}
        onAbrir={onAbrir}
      />,
    );

    expect(screen.queryByText("todas las licitaciones")).toBeNull();
    // Con un alcance elegido, «responder lo buscado» ya no es la pregunta.
    expect(screen.queryByRole("button", { name: /^Responder/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Quitar Mantenimiento de licencias SAP del asistente" }));
    expect(onQuitar).toHaveBeenCalledWith("A");

    fireEvent.click(screen.getByRole("button", { name: "Preguntar por lo marcado" }));
    expect(onAbrir).toHaveBeenCalledTimes(1);
  });
});

describe("pantalla en blanco", () => {
  it("los ejemplos se lanzan con un clic", () => {
    const onPick = vi.fn();
    render(<ConsultasDeEjemplo onPick={onPick} />);

    fireEvent.click(screen.getByRole("button", { name: "baja temeraria" }));

    expect(onPick).toHaveBeenCalledWith("baja temeraria");
  });

  it("junto a los ejemplos se explica qué hace la caja", () => {
    render(<ConsultasDeEjemplo onPick={vi.fn()} />);

    expect(screen.getByText(/se leen como filtros/)).toBeInTheDocument();
  });
});
