/**
 * Las piezas de pantalla del Investigador, cada una con sus props. El estado lo prueba
 * `use-investigador.test.tsx`; la conversación, `components/asistente/__tests__/asistente-panel.test.tsx`.
 */
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { DEFAULT_CONFIG, EJEMPLOS_PREGUNTA } from "../_lib/config-storage";
import type { ChipFiltro } from "../_lib/interpretacion";
import type { SearchResult } from "../_lib/types";
import { paginasPliego, resultado } from "./datos";

const descargarBlob = vi.hoisted(() => vi.fn());
// El CSV se compone con el `csvBlob` de verdad; solo la descarga es un doble.
vi.mock("@/lib/export", async (original) => ({ ...(await original<typeof import("@/lib/export")>()), descargarBlob }));
// Seguir y abrir oportunidad tienen sus propios tests: aquí, que la tarjeta los
// ofrece y sobre qué expediente.
const { conOportunidad, abrirOportunidad, rol } = vi.hoisted(() => ({
  rol: { activo: "member" },
  conOportunidad: new Map<string, number>(),
  abrirOportunidad: vi.fn(),
}));
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: ({ cita }: { cita: { documento_id: number; page_number: number } }) => (
    <div role="dialog">
      documento {cita.documento_id}, página {cita.page_number}
    </div>
  ),
}));
vi.mock("@/hooks/use-organization", () => ({ useRolActivo: () => rol.activo }));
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
import { EnBlanco } from "../_components/investigador-empty";
import { InvestigadorResultCard } from "../_components/investigador-result-card";
import { InvestigadorResults } from "../_components/investigador-results";
import { InvestigadorSearchBar } from "../_components/investigador-search-bar";

const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const pulsar = (name: string | RegExp) => fireEvent.click(boton(name));

describe("InvestigadorResultCard", () => {
  const props = { marcado: false, sinHueco: false, onAlternar: vi.fn() };
  const tarjeta = (extra: Partial<SearchResult> = {}, cambios: Partial<typeof props> = {}) =>
    render(<InvestigadorResultCard result={resultado(extra)} {...props} {...cambios} />);
  const pasaje = (texto: string, extra: Partial<NonNullable<SearchResult["pasaje"]>> = {}) => ({
    documento_id: null,
    tipo: null,
    filename: null,
    page_number: null,
    tramos: [{ texto, resaltado: true }],
    ...extra,
  });

  it("enseña lo que decide el clic y enlaza a la ficha y a la fuente, sin un porcentaje", () => {
    tarjeta({ score: 0.2 });

    expect(screen.getByLabelText("Estado: Publicada")).toBeInTheDocument();
    expect(screen.getByText("Plazo hasta el 12 nov 2099")).toBeInTheDocument();
    expect(screen.getByText("Andalucía")).toBeInTheDocument();
    expect(screen.getByText("Ayuntamiento de Sevilla")).toBeInTheDocument();
    expect(screen.getByText(/800\.000/)).toBeInTheDocument();
    expect(screen.getByText("Publicada el 10 mar 2026")).toBeInTheDocument();
    expect(screen.getByText("ERP")).toBeInTheDocument();
    expect(screen.getByText("SAP")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).toBeNull();
    expect(screen.queryByText(/^(Alta|Media|Baja)$/)).toBeNull();

    const enlace = screen.getByRole("link", { name: "Mantenimiento de licencias SAP" });
    expect(enlace).toHaveAttribute("href", "/detalle?lic=EXP%201%2F2026");
    expect(within(enlace).getByText("licencias").tagName).toBe("MARK");
    const fuente = screen.getByRole("link", { name: /Ver en la fuente/ });
    expect(fuente).toHaveAttribute("href", "https://contrataciondelestado.es/exp-1");
    expect(fuente).toHaveAttribute("target", "_blank");
    expect(fuente).toHaveAttribute("rel", "noopener noreferrer");
  });

  it.each([
    ["qué términos le faltan", { terminos_ausentes: ["temeraria", "baja"] }, "Falta: «temeraria», «baja»"],
    ["que el plazo venció", { fecha_limite: "2020-01-15" }, "Plazo cerrado el 15 ene 2020"],
  ])("dice %s", (_caso, extra, texto) => {
    tarjeta(extra);
    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("calla un extracto que solo repite el título, y lo enseña si detrás casa algo", () => {
    const eco = { texto: "Mantenimiento de licencias SAP", resaltado: false };
    const { container, rerender } = tarjeta({ extracto: [eco] });
    const veces = () => container.textContent!.split("Mantenimiento de licencias SAP").length - 1;
    expect(veces()).toBe(1);

    const casa = { texto: " y su soporte", resaltado: true };
    rerender(<InvestigadorResultCard result={resultado({ extracto: [eco, casa] })} {...props} />);
    expect(veces()).toBe(2);
    expect(screen.getByText("y su soporte")).toBeInTheDocument();
  });

  it("enseña el pasaje del pliego con su documento y su página", () => {
    const documento = { documento_id: 7, tipo: "legal", filename: "PCAP.pdf", page_number: 14 };
    tarjeta({ coincide_en: ["pliego"], extracto: [], pasaje: pasaje("baja temeraria", documento) });

    expect(screen.getByText("Pliego administrativo · PCAP.pdf · p. 14")).toBeInTheDocument();
    expect(screen.getByText("baja temeraria").tagName).toBe("MARK");
    expect(screen.getByText("Coincide en el pliego")).toBeInTheDocument();
  });

  it("abre el pliego por la página citada, o por otra de las que también lo dicen", async () => {
    const documento = { documento_id: 7, tipo: "legal", filename: "PCAP.pdf", page_number: 14 };
    render(
      <InvestigadorResultCard
        result={resultado({ coincide_en: ["pliego"], pasaje: pasaje("baja temeraria", documento) })}
        pliegos={[
          paginasPliego({ documento_id: 7, tipo: "legal", paginas: 20, con_todo: [14, 15] }),
          paginasPliego({ documento_id: 8, tipo: "technical", paginas: 30, con_todo: [3] }),
        ]}
        {...props}
      />,
    );
    pulsar("Ver en el pliego, p. 14");
    expect(await screen.findByRole("dialog")).toHaveTextContent("documento 7, página 14");
    // La citada no se repite entre las demás.
    expect(screen.queryByRole("button", { name: "Pliego administrativo, página 14" })).toBeNull();
    expect(boton("Pliego administrativo, página 15")).toBeInTheDocument();
    pulsar("Pliego técnico, página 3");
    expect(screen.getByRole("dialog")).toHaveTextContent("documento 8, página 3");
  });

  it("un pasaje sin clase conocida ni página se nombra igual", () => {
    tarjeta({ coincide_en: ["anuncio", "pliego"], pasaje: pasaje("fragmento") });

    expect(screen.getByText("Pliego")).toBeInTheDocument();
    // Casa también en el anuncio: no hace falta avisar de que es solo el pliego.
    expect(screen.queryByText("Coincide en el pliego")).toBeNull();
  });

  it("lo que solo trae la búsqueda por significado lo dice, con su fragmento", () => {
    tarjeta({ coincide_en: ["significado"], titulo_tramos: [], extracto: [], pasaje: pasaje("Soporte evolutivo") });

    expect(screen.getByText("Parecido por significado")).toBeInTheDocument();
    expect(screen.getByText("Fragmento parecido del pliego")).toBeInTheDocument();
    expect(screen.getByText("Soporte evolutivo")).toBeInTheDocument();
  });

  it("lo que casa por texto y además se parece lo dice sin esconder lo primero", () => {
    tarjeta({ coincide_en: ["pliego", "significado"] });

    expect(screen.getByText("Coincide en el pliego")).toBeInTheDocument();
    expect(screen.getByText("También por significado")).toBeInTheDocument();
  });

  it("sin datos no inventa nada", () => {
    tarjeta({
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
    });

    expect(screen.getByRole("link", { name: "Sin título" })).toBeInTheDocument();
    expect(screen.queryByText(/Plazo/)).toBeNull();
    expect(screen.queryByText(/Publicada el/)).toBeNull();
    expect(screen.queryByRole("link", { name: /Ver en la fuente/ })).toBeNull();
  });

  it("se marca y se desmarca para el asistente", () => {
    const onAlternar = vi.fn();
    const { rerender } = tarjeta({}, { onAlternar });

    expect(boton(/Preguntar por este/)).toHaveAttribute("aria-pressed", "false");
    pulsar(/Preguntar por este/);
    expect(onAlternar).toHaveBeenCalledWith(resultado());

    rerender(<InvestigadorResultCard result={resultado()} {...props} marcado />);
    expect(boton(/Quitar del asistente/)).toHaveAttribute("aria-pressed", "true");
  });

  it("con tres ya marcados, el cuarto no cabe y dice por qué, también con teclado", () => {
    const onAlternar = vi.fn();
    tarjeta({}, { sinHueco: true, onAlternar });

    // Enfocable: un `disabled` no recibe foco y el motivo no se oiría nunca.
    expect(boton(/Preguntar por este/)).toBeEnabled();
    expect(boton(/Preguntar por este/)).toHaveAttribute("aria-disabled", "true");
    expect(boton(/Preguntar por este/)).toHaveAccessibleDescription(expect.stringContaining("tres expedientes"));
    pulsar(/Preguntar por este/);
    expect(onAlternar).not.toHaveBeenCalled();
  });

  it("se sigue y se abre su oportunidad sin salir de la lista, si puede; si ya la tiene, lleva a ella", () => {
    const { unmount } = tarjeta();
    expect(boton("Seguir")).toHaveAttribute("data-objetivo", "licitacion:EXP 1/2026");
    pulsar("Abrir oportunidad");
    expect(abrirOportunidad).toHaveBeenCalledWith("EXP 1/2026");
    unmount();

    rol.activo = "viewer";
    const deQuienLee = tarjeta();
    rol.activo = "member";
    expect(screen.queryByRole("button", { name: "Abrir oportunidad" })).toBeNull();
    deQuienLee.unmount();

    conOportunidad.set("EXP 1/2026", 12);
    tarjeta();
    expect(screen.getByRole("link", { name: "Ver oportunidad" })).toHaveAttribute("href", "/oportunidades/12");
    expect(screen.queryByRole("button", { name: "Abrir oportunidad" })).toBeNull();
    conOportunidad.clear();
  });
});

describe("InvestigadorResults", () => {
  const DOS = [resultado(), resultado({ id_externo: "B" })];
  const base = {
    results: DOS,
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
  const lista = (cambios: Partial<ComponentProps<typeof InvestigadorResults>> = {}) =>
    render(<InvestigadorResults {...base} {...cambios} />);

  it("cuenta los resultados, dice por qué camino llegaron y lleva la búsqueda a una alerta", () => {
    lista();

    expect(screen.getByRole("heading", { name: "2 resultados" })).toBeInTheDocument();
    expect(screen.getByText("Por texto")).toBeInTheDocument();
    expect(screen.getByText(/dentro de los pliegos/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Crear alerta/ })).toHaveAttribute("href", base.alerta.href);
    expect(screen.queryByText(/Una alerta no guarda/)).toBeNull();
    // Con un solo grupo no hay rótulos: las tarjetas cuelgan de la lista.
    expect(screen.queryByText("Con todas tus palabras")).toBeNull();
    expect(screen.getAllByRole("heading", { level: 3 })).toHaveLength(2);
  });

  it("el recuento se anuncia al llegar, en la misma región que la espera", () => {
    const { rerender } = lista({ results: null });
    const region = screen.getByRole("status");
    expect(region).toHaveTextContent("Buscando");
    rerender(<InvestigadorResults {...base} />);
    expect(screen.getByRole("status")).toBe(region);
    expect(region).toHaveTextContent("Resultado: 2 resultados");
  });

  it("un fallo lo dice su panel, y se puede reintentar", () => {
    const onRetry = vi.fn();
    lista({ results: null, error: new Error("x"), onRetry });
    expect(screen.getByRole("heading", { name: "No se pudo buscar" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    pulsar("Reintentar");
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("si solo lo dicen los pliegos, el titular no se queda en el cero", () => {
    lista({ total: 0, pliegos: [paginasPliego({ con_todo: [3] })] });
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Pero hay pliegos que sí lo dicen.");
  });

  it("uno solo va en singular", () => {
    lista({ results: [resultado()] });
    expect(screen.getByRole("heading", { name: "1 resultado" })).toBeInTheDocument();
  });

  it("dice qué filtros no se lleva la alerta antes de crearla", () => {
    lista({ alerta: { ...base.alerta, sinGuardar: ["Sevilla o Cádiz", "Negociado o Abierto"] } });
    expect(screen.getByText(/Una alerta no guarda «Sevilla o Cádiz», «Negociado o Abierto»/)).toBeInTheDocument();
  });

  it("con el total contado dice cuántos hay, no cuántos caben", () => {
    lista({ total: 1396, hayMas: true });
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("1396 anuncios con lo que buscas");
    expect(screen.getByText("Se muestran los 2 primeros")).toBeInTheDocument();
  });

  it("separa lo que tiene todas tus palabras de lo que solo tiene una parte", () => {
    lista({
      results: [
        resultado({ id_externo: "A" }),
        resultado({ id_externo: "P", coincide_en: ["pliego"] }),
        resultado({ id_externo: "S", coincide_en: ["significado"] }),
        resultado({ id_externo: "F", terminos_ausentes: ["hospital"] }),
      ],
    });

    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Con todas tus palabras",
      "Parecidos por significado",
      "Solo con parte de tus palabras",
    ]);
    // Los títulos de las tarjetas cuelgan del grupo.
    expect(screen.getAllByRole("heading", { level: 4 })).toHaveLength(4);
  });

  it("se reordena desde la lista", () => {
    const onOrdenar = vi.fn();
    lista({ onOrdenar });
    const orden = screen.getByRole("combobox", { name: "Ordenar por" });

    expect(orden).toHaveDisplayValue("Relevancia");
    fireEvent.change(orden, { target: { value: "plazo" } });
    expect(onOrdenar).toHaveBeenCalledWith("plazo");
  });

  it("sin palabras no ofrece relevancia, y la coincidencia literal no se ordena", () => {
    const { rerender } = lista({ source: "filtros" });
    expect(screen.queryByRole("option", { name: "Relevancia" })).toBeNull();
    expect(screen.getByRole("combobox", { name: "Ordenar por" })).toHaveDisplayValue("Más recientes");

    rerender(<InvestigadorResults {...base} source="like" />);
    expect(screen.queryByRole("combobox", { name: "Ordenar por" })).toBeNull();
  });

  it("exporta lo que hay en pantalla", async () => {
    lista();
    pulsar(/Exportar CSV/);
    // El código del CSV llega al pedirlo, no con la pantalla.
    await waitFor(() => expect(descargarBlob).toHaveBeenCalledTimes(1));
    const csv: string = await descargarBlob.mock.calls[0][1].text();
    expect(csv.split("\n").slice(1)).toEqual([
      expect.stringMatching(/^"EXP 1\/2026";"Mantenimiento de licencias SAP";.*;"fts"$/),
      expect.stringMatching(/^"B";"Mantenimiento de licencias SAP";.*;"fts"$/),
    ]);
  });

  it("marca en la lista los resultados que ya son del asistente, y cierra el cupo al resto", () => {
    lista({ seleccion: [{ id: "EXP 1/2026", titulo: "Mantenimiento" }], seleccionLlena: true });
    expect(boton(/Quitar del asistente/)).toBeEnabled();
    expect(boton(/Preguntar por este/)).toHaveAttribute("aria-disabled", "true");
  });

  it("con más resultados de los que enseña, ofrece la siguiente tanda", () => {
    const onMostrarMas = vi.fn();
    lista({ results: [resultado()], hayMas: true, onMostrarMas });

    expect(screen.getByRole("heading", { name: /Los primeros 1 resultado/ })).toBeInTheDocument();
    pulsar("Mostrar más resultados");
    expect(onMostrarMas).toHaveBeenCalledTimes(1);
  });

  it("mientras llega la siguiente tanda, el botón lo dice y no se repite", () => {
    lista({ hayMas: true, onMostrarMas: vi.fn(), cargandoMas: true });
    expect(boton("Cargando…")).toBeDisabled();
  });

  it("en el tope, pide afinar en vez de ofrecer más", () => {
    lista({ hayMas: true, onMostrarMas: null });
    expect(screen.queryByRole("button", { name: "Mostrar más resultados" })).toBeNull();
    expect(screen.getByText(/afina la búsqueda/)).toBeInTheDocument();
  });

  it("sin resultados no ofrece exportar y sugiere otras palabras", () => {
    lista({ results: [] });
    expect(screen.getByText("Sin resultados")).toBeInTheDocument();
    expect(screen.getByText(/basta con que aparezca alguna/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Exportar CSV/ })).toBeNull();
  });

  it("sin resultados con el ámbito puesto, ofrece buscar sin él", () => {
    const onBuscarSinAmbito = vi.fn();
    lista({ results: [], hayAmbito: true, onBuscarSinAmbito });
    expect(screen.getByText(/El ámbito puede estar dejándolo todo fuera/)).toBeInTheDocument();
    pulsar("Buscar sin el ámbito");
    expect(onBuscarSinAmbito).toHaveBeenCalledTimes(1);
  });

  it("sin resultados con filtros entendidos, ofrece buscar el texto tal cual", () => {
    const onBuscarTalCual = vi.fn();
    lista({ results: [], hayFiltrosEntendidos: true, onBuscarTalCual });
    pulsar("Buscar el texto tal cual");
    expect(onBuscarTalCual).toHaveBeenCalledTimes(1);
  });
});

describe("InvestigadorSearchBar", () => {
  const base = {
    texto: "",
    onTextoChange: vi.fn(),
    onSubmit: vi.fn(),
    busy: false,
    onNueva: vi.fn(),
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
  const barra = (cambios: Partial<ComponentProps<typeof InvestigadorSearchBar>> = {}) =>
    render(<InvestigadorSearchBar {...base} {...cambios} />);
  const entendido: ChipFiltro[] = [
    { filtro: "lugar", texto: "Andalucía" },
    { filtro: "en_plazo", texto: "En plazo" },
  ];

  it("es una sola caja, sin selector de modo, con el tope que la búsqueda admite", () => {
    const onTextoChange = vi.fn();
    barra({ onTextoChange });

    expect(screen.getByRole("search")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Modo" })).toBeNull();
    const caja = screen.getByRole("textbox", { name: "Busca o pregunta" });
    expect(caja).toHaveAttribute("maxLength", "500");
    fireEvent.change(caja, { target: { value: "sap" } });
    expect(onTextoChange).toHaveBeenCalledWith("sap");
  });

  it("sin texto no se puede buscar; con texto, Enter busca", () => {
    const onSubmit = vi.fn();
    const { rerender } = barra({ onSubmit });
    expect(boton("Buscar")).toBeDisabled();

    rerender(<InvestigadorSearchBar {...base} texto="licencias sap" onSubmit={onSubmit} />);
    fireEvent.submit(screen.getByRole("search"));
    expect(onSubmit).toHaveBeenCalledWith();
  });

  it("mientras llega la respuesta, el botón lo dice y no se pulsa", () => {
    barra({ texto: "sap", busy: true });
    expect(boton("Buscando…")).toBeDisabled();
  });

  it("en blanco explica qué hace la caja; con una búsqueda hecha, deja empezar otra con el foco en ella", () => {
    const onNueva = vi.fn();
    const { rerender } = barra({ enBlanco: true, onNueva });
    expect(screen.getByText(/se leen como filtros/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nueva búsqueda" })).toBeNull();

    rerender(<InvestigadorSearchBar {...base} texto="sap" onNueva={onNueva} />);
    pulsar("Nueva búsqueda");
    expect(onNueva).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("textbox", { name: "Busca o pregunta" })).toHaveFocus();
  });

  it("con una búsqueda hecha, las recientes siguen a mano; en blanco van en el papel, no aquí", () => {
    const onSubmit = vi.fn();
    const recientes = { history: ["licencias sap", "oracle"], onSubmit };
    const { rerender } = barra({ ...recientes, enBlanco: true });
    expect(screen.queryByRole("group", { name: "Búsquedas recientes" })).toBeNull();

    // La que se está viendo no se ofrece.
    rerender(<InvestigadorSearchBar {...base} {...recientes} texto="licencias sap" />);
    const grupo = within(screen.getByRole("group", { name: "Búsquedas recientes" }));
    expect(grupo.getAllByRole("button").map((b) => b.textContent)).toEqual(["oracle"]);
    fireEvent.click(grupo.getByRole("button", { name: "oracle" }));
    expect(onSubmit).toHaveBeenCalledWith("oracle");
  });

  it("enseña por separado el ámbito y lo entendido, y cada filtro se quita solo", () => {
    const onQuitarFiltro = vi.fn();
    barra({ ambito: ["Madrid"], entendido, onQuitarFiltro });

    expect(screen.getByText("Tu ámbito está aplicado: Madrid.")).toBeInTheDocument();
    expect(screen.getByText("Entendido de tu frase")).toBeInTheDocument();
    expect(screen.getByText("En plazo")).toBeInTheDocument();
    // Un tercio de lo abierto no publica fecha límite: se dice que queda fuera.
    expect(screen.getByText(/deja fuera lo que no publica su fecha límite/)).toBeInTheDocument();

    pulsar("Quitar el filtro «Andalucía»");
    expect(onQuitarFiltro).toHaveBeenCalledExactlyOnceWith("lugar");
  });

  it("lo quitado se recupera, también si ya no queda ningún filtro", () => {
    const onLeerFrase = vi.fn();
    barra({ hayQuitados: true, onLeerFrase });
    pulsar("Recuperar los quitados");
    expect(onLeerFrase).toHaveBeenCalledTimes(1);
  });

  it("el ámbito se deja de aplicar y se vuelve a aplicar desde su línea", () => {
    const props = { ...base, ambito: ["Madrid"], onAmbitoAplicadoChange: vi.fn() };
    const { rerender } = render(<InvestigadorSearchBar {...props} avisoAmbito="Manda el ámbito." />);
    expect(screen.getByText("Manda el ámbito.")).toBeInTheDocument();
    pulsar("Buscar sin el ámbito");
    expect(props.onAmbitoAplicadoChange).toHaveBeenLastCalledWith(false);

    rerender(<InvestigadorSearchBar {...props} ambitoAplicado={false} />);
    // La barra lo sigue enseñando puesto: aquí se dice que no acota.
    expect(screen.getByText("Tu ámbito no está aplicado.")).toBeInTheDocument();
    expect(screen.queryByText(/Madrid/)).toBeNull();
    pulsar("Aplicarlo");
    expect(props.onAmbitoAplicadoChange).toHaveBeenLastCalledWith(true);
  });

  it("dice con qué palabras se buscó si no son las escritas", () => {
    barra({ buscadoComo: "mantenimiento sap" });
    expect(screen.getByText("Se buscó «mantenimiento sap»")).toBeInTheDocument();
    // Sin filtros leídos no hay nada que «tal cual» deshaga.
    expect(screen.queryByRole("button", { name: "Buscar el texto tal cual" })).toBeNull();
  });

  it("lo entendido se puede deshacer, y volver a pedir", () => {
    const props = { ...base, onBuscarTalCual: vi.fn(), onLeerFrase: vi.fn() };
    const { rerender } = render(<InvestigadorSearchBar {...props} entendido={entendido} />);
    pulsar("Buscar el texto tal cual");
    expect(props.onBuscarTalCual).toHaveBeenCalledTimes(1);

    rerender(<InvestigadorSearchBar {...props} talCual />);
    expect(screen.getByText(/sin leer filtros en la frase/)).toBeInTheDocument();
    pulsar("Volver a leerlos");
    expect(props.onLeerFrase).toHaveBeenCalledTimes(1);
  });
});

describe("InvestigadorConfigPanel", () => {
  const base = { config: DEFAULT_CONFIG, onChange: vi.fn(), models: ["modelo-a"], fusionDisponible: false };

  // El cuerpo llega en un chunk aparte al desplegarse: se espera con `findBy*`.
  it("arranca plegado, se abre con su botón y calla «Tipo de coincidencia» si no gobierna nada", async () => {
    render(<InvestigadorConfigPanel {...base} />);
    const opciones = boton("Opciones avanzadas");
    expect(opciones).toHaveAttribute("aria-expanded", "false");
    expect(document.getElementById(opciones.getAttribute("aria-controls") ?? "")).not.toBeNull();
    expect(screen.queryByText("Resultados")).toBeNull();

    fireEvent.click(opciones);

    expect(opciones).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("Resultados")).toBeVisible();
    expect(screen.queryByText("Tipo de coincidencia")).toBeNull();
    expect(screen.queryByText("Por significado")).toBeNull();
  });

  it("y lo ofrece cuando la búsqueda combina significado y texto", async () => {
    render(<InvestigadorConfigPanel {...base} fusionDisponible />);
    pulsar("Opciones avanzadas");
    expect(await screen.findByText("Tipo de coincidencia")).toBeInTheDocument();
    expect(screen.getByText("Solo palabras")).toBeInTheDocument();
  });

  it("arrastrar «Resultados» no aplica nada hasta soltar", async () => {
    const onChange = vi.fn();
    render(<InvestigadorConfigPanel {...base} onChange={onChange} />);
    pulsar("Opciones avanzadas");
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
    expect(onChange).toHaveBeenCalledExactlyOnceWith({ topK: 31 });
  });

  it("con el teclado, cada flecha en «Resultados» se aplica una vez", async () => {
    const onChange = vi.fn();
    render(<InvestigadorConfigPanel {...base} onChange={onChange} />);
    pulsar("Opciones avanzadas");

    fireEvent.keyDown(await screen.findByRole("slider", { name: "Resultados" }), { key: "ArrowRight" });

    expect(onChange).toHaveBeenCalledExactlyOnceWith({ topK: DEFAULT_CONFIG.topK + 1 });
    expect(screen.getByText(String(DEFAULT_CONFIG.topK + 1))).toBeInTheDocument();
  });

  it("comparte su línea con lo que se le ponga a la izquierda", () => {
    render(
      <InvestigadorConfigPanel {...base}>
        <p>Asistente</p>
      </InvestigadorConfigPanel>,
    );
    expect(screen.getByText("Asistente").parentElement).toContainElement(boton("Opciones avanzadas"));
  });
});

describe("InvestigadorAsistente", () => {
  const asistente = (cambios: Partial<ComponentProps<typeof InvestigadorAsistente>> = {}) => {
    const props = { onPreguntar: vi.fn(), onQuitar: vi.fn(), onAbrir: vi.fn() };
    render(<InvestigadorAsistente consulta="licencias sap" filtros={{}} seleccion={[]} {...props} {...cambios} />);
    return props;
  };

  it("sin marcar, responde sobre todas lo que se buscó, o vuelve a la conversación donde estaba", () => {
    const { onPreguntar, onAbrir } = asistente();

    expect(screen.getByText("todas las licitaciones")).toBeInTheDocument();
    pulsar("Responder «licencias sap»");
    expect(onPreguntar).toHaveBeenCalledWith("licencias sap", { nueva: true });
    pulsar("Abrir el asistente");
    expect(onAbrir).toHaveBeenCalledTimes(1);
  });

  it("con el ámbito aplicado dice que responde sobre él, no sobre todas", () => {
    asistente({ filtros: { tecnologia: ["SAP"] } });
    expect(screen.getByText("las licitaciones de tu ámbito")).toBeInTheDocument();
  });

  it("con resultados marcados dice sobre cuáles responde, y se quitan desde ahí", () => {
    const { onQuitar, onAbrir } = asistente({ seleccion: [{ id: "A", titulo: "Mantenimiento de licencias SAP" }] });

    expect(screen.getByRole("heading", { name: "1 de 3 marcado" })).toBeInTheDocument();
    expect(screen.queryByText("todas las licitaciones")).toBeNull();
    // Con un alcance elegido, «responder lo buscado» ya no es la pregunta.
    expect(screen.queryByRole("button", { name: /^Responder/ })).toBeNull();
    pulsar("Quitar Mantenimiento de licencias SAP del asistente");
    expect(onQuitar).toHaveBeenCalledWith("A");
    pulsar("Preguntar por lo marcado");
    expect(onAbrir).toHaveBeenCalledTimes(1);
  });
});

describe("EnBlanco", () => {
  it("los ejemplos y las búsquedas recientes se lanzan con un clic", () => {
    const onPick = vi.fn();
    render(<EnBlanco onPick={onPick} history={["licencias sap", "oracle"]} />);
    pulsar("baja temeraria");
    expect(onPick).toHaveBeenLastCalledWith("baja temeraria");
    expect(screen.getByRole("heading", { name: "Búsquedas recientes" })).toBeInTheDocument();
    pulsar("oracle");
    expect(onPick).toHaveBeenLastCalledWith("oracle");
  });

  it("sin recientes no hay apartado vacío, y con las preguntas encendidas los ejemplos son preguntas", () => {
    const onPick = vi.fn();
    render(<EnBlanco onPick={onPick} history={[]} preguntas />);
    expect(screen.queryByRole("heading", { name: "Búsquedas recientes" })).toBeNull();
    for (const ejemplo of EJEMPLOS_PREGUNTA) expect(boton(ejemplo)).toBeInTheDocument();
  });
});
