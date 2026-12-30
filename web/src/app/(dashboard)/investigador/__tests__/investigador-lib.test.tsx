/** Las piezas puras del Investigador: resaltado, ajustes, CSV, preguntas, lo entendido, plazo y fuente. */
import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { TextoResaltado } from "../_lib/highlight";
import {
  DEFAULT_CONFIG,
  EJEMPLOS,
  historialSubido,
  historyKey,
  historySubidoKey,
  loadConfig,
  loadHistory,
  marcarHistorialSubido,
  saveConfig,
  saveHistory,
} from "../_lib/config-storage";
import { exportCSV } from "../_lib/export-csv";
import { agrupar, encabezado } from "../_lib/grupos";
import { alertaDeBusqueda, avisoDeAmbito, chipsDeInterpretacion, textoBuscado } from "../_lib/interpretacion";
import { mismaBusqueda } from "../_lib/paginas";
import { plazoDe } from "../_lib/plazo";
import { esPregunta } from "../_lib/pregunta";
import { SOURCE_HINTS, SOURCE_LABELS, sourceHint, sourceLabel } from "../_lib/source-label";
import type { SearchResult } from "../_lib/types";
import { interpretacion, resultado } from "./datos";

const descargarBlob = vi.hoisted(() => vi.fn<(nombre: string, blob: Blob, recurso: "investigador") => void>());
// El CSV se compone con el `csvBlob` de verdad; solo la descarga es un doble.
vi.mock("@/lib/export", async (original) => ({ ...(await original<typeof import("@/lib/export")>()), descargarBlob }));

describe("TextoResaltado", () => {
  it("marca los tramos que casan y deja el resto como texto", () => {
    render(
      <p>
        <TextoResaltado tramos={resultado().titulo_tramos} />
      </p>,
    );
    expect(screen.getByText("licencias").tagName).toBe("MARK");
    expect(screen.getByText(/Mantenimiento de/).tagName).toBe("P");
  });

  it("sin tramos enseña la alternativa", () => {
    render(<TextoResaltado tramos={[]} alternativa="Título sin marcar" />);
    expect(screen.getByText("Título sin marcar")).toBeInTheDocument();
  });

  it("un texto de terceros con marcado no se interpreta", () => {
    const texto = "<img src=x onerror=alert(1)>";
    const { container } = render(<TextoResaltado tramos={[{ texto, resaltado: true }]} />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(texto).tagName).toBe("MARK");
  });
});

describe("lo guardado en este navegador", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it.each([
    ["sin nada guardado", null, {}],
    ["sin las claves que el guardado no trae", { topK: 25 }, { topK: 25 }],
    [
      "con valores fuera de rango, que serían un 422 en cada búsqueda",
      { topK: 500, alpha: -3, model: 7, aplicarAmbito: "si" },
      { topK: 50, alpha: 0 },
    ],
    // `useGlobalFilters: false` lo escribía la propia pantalla: no era decisión de nadie.
    ["con el «no» de fábrica al ámbito", { topK: 25, useGlobalFilters: false }, { topK: 25, aplicarAmbito: true }],
  ])("loadConfig, %s, completa con los valores por defecto", (_caso, guardado, esperado) => {
    if (guardado) window.localStorage.setItem("lsap:v1:investigador_config", JSON.stringify(guardado));
    expect(loadConfig()).toEqual({ ...DEFAULT_CONFIG, ...esperado });
  });

  it("la configuración guardada se vuelve a leer", () => {
    const config = { ...DEFAULT_CONFIG, alpha: 0.25, model: "gpt-x", aplicarAmbito: false };
    saveConfig(config);
    expect(loadConfig()).toEqual(config);
  });

  it("un historial que no es una lista de textos no rompe la pantalla", () => {
    window.localStorage.setItem("lsap:v1:search_history:1", JSON.stringify(["sap", 3, null, "oracle"]));
    expect(loadHistory(1)).toEqual(["sap", "oracle"]);
    window.localStorage.setItem("lsap:v1:search_history:1", JSON.stringify({ sap: 1 }));
    expect(loadHistory(1)).toEqual([]);
  });

  it("aísla el historial y la marca de migración entre usuarios distintos", () => {
    expect([historyKey(1), historySubidoKey(1)]).toEqual(["search_history:1", "search_history_subido:1"]);

    saveHistory(["sap madrid", "baja temeraria"], 1);
    marcarHistorialSubido(1);
    saveHistory(["oracle andalucía"], 2);

    expect(loadHistory(1)).toEqual(["sap madrid", "baja temeraria"]);
    expect(historialSubido(1)).toBe(true);
    expect(loadHistory(2)).toEqual(["oracle andalucía"]);
    expect(historialSubido(2)).toBe(false);

    // Por correo la identidad se normaliza (espacios y mayúsculas).
    saveHistory(["s/4hana"], " Ana@Example.com ");
    expect(loadHistory("ana@example.com")).toEqual(["s/4hana"]);
    expect(loadHistory("bruno@example.com")).toEqual([]);
  });

  it("sin identidad no lee historial compartido ni escribe claves sin ámbito", () => {
    const compartida = JSON.stringify(["consulta compartida"]);
    window.localStorage.setItem("lsap:v1:search_history", compartida);
    window.localStorage.setItem("lsap:v1:search_history_subido", "true");

    for (const sinIdentidad of [undefined, null, "", "   ", Number.NaN]) {
      expect(historyKey(sinIdentidad)).toBeNull();
      expect(historySubidoKey(sinIdentidad)).toBeNull();
      expect(loadHistory(sinIdentidad)).toEqual([]);
      expect(historialSubido(sinIdentidad)).toBe(false);
      saveHistory(["intento sin identidad"], sinIdentidad);
      marcarHistorialSubido(sinIdentidad);
    }

    expect(window.localStorage).toHaveLength(2);
    expect(window.localStorage.getItem("lsap:v1:search_history")).toBe(compartida);
  });
});

describe("exportCSV", () => {
  async function csvEmitido(extra: Partial<SearchResult>, source: string | null = null) {
    descargarBlob.mockClear();
    exportCSV([resultado(extra)], source);
    // Por `descargarBlob`, que es lo que mide la descarga.
    expect(descargarBlob).toHaveBeenCalledExactlyOnceWith(expect.anything(), expect.anything(), "investigador");
    return descargarBlob.mock.calls[0][1];
  }

  it("dice dónde casa cada resultado, no un porcentaje, y la fuente de la respuesta en cada fila", async () => {
    const blob = await csvEmitido({ coincide_en: ["anuncio", "pliego"] }, "fts");
    const [cabecera, fila] = (await blob.text()).split("\n");
    expect(cabecera).toContain("coincide_en");
    expect(cabecera).not.toContain("score");
    expect(cabecera.split(";").at(-1)).toBe('"source"');
    expect(fila).toContain('"anuncio+pliego"');
    expect(fila.split(";").at(-1)).toBe('"fts"');
    // Sin el BOM de UTF-8, Excel rompe las tildes.
    const bytes = new Uint8Array(await blob.arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
  });

  it.each([
    ["las comillas del título", { titulo: 'Obra "grande"' }, '"Obra ""grande"""'],
    ["un id con comas o punto y coma", { id_externo: "7783/2025; ABI, MIXTO" }, '\n"7783/2025; ABI, MIXTO";'],
    ["un título que empieza como fórmula", { titulo: '=HYPERLINK("http://x")' }, `"'=HYPERLINK(""http://x"")"`],
  ])("escapa %s", async (_caso, extra, celda) => {
    expect(await (await csvEmitido(extra)).text()).toContain(celda);
  });
});

describe("esPregunta", () => {
  // Unas palabras sueltas no despiertan al asistente: cuesta y tarda.
  it.each([
    ["¿Qué es un PCAP y qué contiene?", true],
    ["Que licitaciones han tenido bajada temeraria?", true],
    ["Puedes mirar licitaciones relacionadas con licencia", true],
    ["cuántas licitaciones de SAP hay en Madrid", true],
    ["por qué se anulan los concursos", true],
    ["Resumen de licitaciones de mantenimiento en Madrid", true],
    ["dame las de Oracle", true],
    ["licencias SAP", false],
    ["mantenimiento SAP abiertas en Andalucía", false],
    ["baja temeraria", false],
    ["últimas licitaciones de S/4HANA", false],
    ["por lotes", false],
    ["   ", false],
  ])("«%s» → %s", (texto, esperado) => {
    expect(esPregunta(texto)).toBe(esperado);
  });

  it("los ejemplos de la pantalla enseñan los dos casos", () => {
    expect(new Set(EJEMPLOS.map(esPregunta))).toEqual(new Set([true, false]));
  });
});

describe("chipsDeInterpretacion", () => {
  it("sin filtros entendidos no hay chips", () => {
    expect(chipsDeInterpretacion(interpretacion())).toEqual([]);
    expect(chipsDeInterpretacion(null)).toEqual([]);
  });

  it("pone cada filtro en palabras, con la dimensión que quita su «×»", () => {
    const chips = chipsDeInterpretacion(
      interpretacion({
        ccaa: ["Madrid", "Cataluña"],
        importe_min: 500000,
        en_plazo: true,
        fecha_desde: "2025-01-01",
        // El orden no es un filtro: lo enseña el selector de la lista.
        orden: "recientes",
      }),
    );
    expect(chips).toEqual([
      { filtro: "lugar", texto: "Madrid o Cataluña" },
      { filtro: "importe", texto: expect.stringMatching(/^Más de 500\.000/) },
      { filtro: "en_plazo", texto: "En plazo" },
      { filtro: "publicacion", texto: "Publicadas desde el 1 ene 2025" },
    ]);
  });

  it("comunidad y provincia son un solo filtro de lugar", () => {
    expect(chipsDeInterpretacion(interpretacion({ ccaa: ["Murcia"], provincia: ["Sevilla"] }))).toEqual([
      { filtro: "lugar", texto: "Murcia o Sevilla" },
    ]);
  });

  it.each([
    ["«sin adjudicar» no es «en plazo»", { solo_abiertas: true }, /^Sin adjudicar$/],
    ["un rango de importe", { importe_min: 100000, importe_max: 500000 }, /^Entre 100\.000.* y 500\.000/],
    [
      "un rango de publicación",
      { fecha_desde: "2025-01-01", fecha_hasta: "2025-12-31" },
      /^Publicadas del 1 ene 2025 al 31 dic 2025$/,
    ],
    [
      "un rango de cierre",
      { cierre_desde: "2026-10-09", cierre_hasta: "2026-10-11" },
      /^Cierran del 9 oct 2026 al 11 oct 2026$/,
    ],
    ["un solo día de cierre", { cierre_desde: "2026-11-30", cierre_hasta: "2026-11-30" }, /^Cierran el 30 nov 2026$/],
    [
      "el procedimiento, por su nombre y no su código",
      { procedimiento: ["6"], procedimiento_etiquetas: ["Contrato menor"] },
      /^Procedimiento: Contrato menor$/,
    ],
    [
      "el órgano, con la grafía con que se escribió",
      { organo: ["Ayuntamiento de Valencia", "cabildo de tenerife"] },
      /^Órgano: Ayuntamiento de Valencia o cabildo de tenerife$/,
    ],
  ])("un solo chip: %s", (_caso, extra, texto) => {
    const chips = chipsDeInterpretacion(interpretacion(extra));
    expect(chips.map((chip) => chip.texto)).toEqual([expect.stringMatching(texto)]);
  });
});

it("avisoDeAmbito dice lo que la frase pedía y el ámbito no dejó aplicar", () => {
  expect(avisoDeAmbito(interpretacion({ ignorado_por_ambito: ["lugar", "publicacion"] }))).toBe(
    "Tu frase también dice el lugar y las fechas, pero manda el ámbito.",
  );
  expect(avisoDeAmbito(interpretacion())).toBeNull();
  expect(avisoDeAmbito(null)).toBeNull();
});

describe("agrupar", () => {
  it("parte la lista por cuánto casa, en su orden, y sin grupos vacíos", () => {
    const grupos = agrupar([
      resultado({ id_externo: "anuncio" }),
      resultado({ id_externo: "pliego", coincide_en: ["pliego", "significado"] }),
      resultado({ id_externo: "parte", terminos_ausentes: ["hospital"] }),
    ]);

    expect(grupos.map((g) => [g.titulo, g.resultados.map((r) => r.id_externo)])).toEqual([
      ["Con todas tus palabras", ["anuncio", "pliego"]],
      ["Solo con parte de tus palabras", ["parte"]],
    ]);
  });

  it("lo que solo se parece va aparte aunque le falten palabras", () => {
    const grupos = agrupar([resultado({ coincide_en: ["significado"], terminos_ausentes: ["sap"] })]);
    expect(grupos.map((g) => g.titulo)).toEqual(["Parecidos por significado"]);
  });
});

it.each([
  // Sin total no se inventa cuántos hay.
  ["Los primeros 10 resultados", {}],
  ["1 resultado", { enPantalla: 1, hayMas: false }],
  ["522 anuncios con todas tus palabras", { total: 522 }],
  ["1 anuncio con «sap»", { total: 1, interpretacion: interpretacion({ terminos: ["sap"] }) }],
  // Cero anuncios y aun así hay lista: lo que casa solo en parte.
  ["Ningún anuncio con todas tus palabras", { total: 0 }],
  ["12 licitaciones", { source: "filtros", total: 12 }],
  ["Ninguna licitación", { source: "filtros", total: 0 }],
])("encabezado: «%s»", (texto, extra) => {
  const base = { enPantalla: 10, hayMas: true, total: null, source: "fts", interpretacion: interpretacion() };
  expect(encabezado({ ...base, ...extra })).toBe(texto);
});

it("textoBuscado dice con qué palabras se buscó solo si no son las escritas", () => {
  const leida = interpretacion({ texto: "licencias sap" });
  expect(textoBuscado(leida, "Puedes mirar licencias SAP en Andalucía")).toBe("licencias sap");
  expect(textoBuscado(leida, "Licencias  SAP")).toBeNull();
  expect(textoBuscado(interpretacion({ texto: "" }), "abiertas en Madrid")).toBeNull();
  expect(textoBuscado(null, "sap")).toBeNull();
});

describe("mismaBusqueda", () => {
  const peticion = { q: "sap", top_k: 20, alpha: 0.7, interpretar: true };

  it.each([
    ["«Mostrar más»", { top_k: 10 }, true],
    ["reordenar", { orden: "plazo" }, true],
    ["otra frase", { q: "oracle" }, false],
    ["otro ámbito", { ccaa: ["Madrid"] }, false],
    ["un filtro quitado", { omitir: ["lugar"] }, false],
  ])("%s", (_caso, extra, esperado) => {
    expect(mismaBusqueda(["investigador", "busqueda", { ...peticion, ...extra }], peticion)).toBe(esperado);
  });

  it("sin búsqueda anterior no es la misma", () => {
    expect(mismaBusqueda(undefined, peticion)).toBe(false);
  });
});

describe("alertaDeBusqueda", () => {
  function alerta(datos: Partial<Parameters<typeof alertaDeBusqueda>[0]>) {
    const base = { consulta: "", ccaa: [], tecnologia: [], interpretacion: null };
    const { href, sinGuardar } = alertaDeBusqueda({ ...base, ...datos });
    const url = new URL(href, "https://tenderflow.test");
    expect(url.pathname).toBe("/mi-watchlist");
    return [JSON.parse(url.searchParams.get("prefill") ?? "{}"), sinGuardar];
  }
  const q = "mantenimiento sap";

  it("lleva la búsqueda con las claves que lee «Nueva regla»", () => {
    // `mi-watchlist/_hooks/use-watchlist-rules.ts::prefillToFormState`.
    const leida = interpretacion({
      ccaa: ["Andalucía"],
      importe_min: 500000,
      en_plazo: true,
      organo: ["Ayuntamiento de Valencia, Distrito 3"],
      procedimiento: ["6"],
      procedimiento_etiquetas: ["Contrato menor"],
    });
    const prefill = {
      q,
      ccaa: "Andalucía",
      tecnologia: "SAP",
      importe_min: "500000",
      plazo_min_dias: "0",
      organo: "Ayuntamiento de Valencia, Distrito 3",
      procedimiento: "6",
    };
    expect(alerta({ tecnologia: ["SAP"], interpretacion: leida })).toEqual([prefill, []]);
  });

  it("lo que no hay no viaja", () => {
    expect(alerta({ consulta: " sap " })).toEqual([{ q: "sap" }, []]);
  });

  it("dos valores de una dimensión no se recortan a uno: se avisa", () => {
    const leida = interpretacion({ procedimiento: ["3", "4"], procedimiento_etiquetas: ["Negociado", "Abierto"] });
    expect(alerta({ ccaa: ["Andalucía", "Madrid"], interpretacion: leida })).toEqual([
      { q },
      ["Andalucía o Madrid", "Negociado o Abierto"],
    ]);
  });

  it("la provincia, el importe máximo y la ventana de cierre se guardan con la regla", () => {
    const cierre = { cierre_desde: "2027-01-01", cierre_hasta: "2027-12-31" };
    // `solo_abiertas`: una regla ya solo trae lo que admite ofertas, no hay nada que avisar.
    const leida = interpretacion({ provincia: ["Sevilla"], importe_max: 500000, solo_abiertas: true, ...cierre });
    expect(alerta({ interpretacion: leida })).toEqual([
      { q, provincia: "Sevilla", importe_max: "500000", ...cierre },
      [],
    ]);
  });

  // Guardar los dos pediría que se cumplieran a la vez.
  it.each([
    ["dos provincias", { provincia: ["Sevilla", "Cádiz"] }, "Sevilla o Cádiz"],
    ["comunidad y provincia", { ccaa: ["Madrid"], provincia: ["Sevilla"] }, "Madrid o Sevilla"],
  ])("dos lugares de la frase son una alternativa y no caben: %s", (_caso, extra, aviso) => {
    expect(alerta({ interpretacion: interpretacion(extra) })).toEqual([{ q }, [aviso]]);
  });

  it("la comunidad de la barra y la provincia de la frase se guardan juntas", () => {
    expect(alerta({ ccaa: ["Andalucia"], interpretacion: interpretacion({ provincia: ["Sevilla"] }) })).toEqual([
      { q, ccaa: "Andalucia", provincia: "Sevilla" },
      [],
    ]);
  });
});

describe("plazoDe", () => {
  const MEDIODIA = "2026-10-09T12:00:00";

  it.each([null, "", "pronto"])("con la fecha «%s» no dice nada", (fecha) => {
    expect(plazoDe(fecha, new Date(MEDIODIA))).toBeNull();
  });

  it.each([
    ["futuro", "2026-11-12", MEDIODIA, "Plazo hasta el 12 nov 2026", false],
    ["pasado", "2026-03-03", MEDIODIA, "Plazo cerrado el 3 mar 2026", true],
    ["el día del cierre", "2026-10-09", MEDIODIA, "Plazo hasta el 9 oct 2026", false],
    // La misma regla que la ficha pública: abierto hasta que acaba el día.
    ["pasada la hora", "2026-10-09T12:00:00Z", "2026-10-09T18:00:00Z", "Plazo hasta el 9 oct 2026", false],
    ["el día después", "2026-10-08T12:00:00Z", "2026-10-09T18:00:00Z", "Plazo cerrado el 8 oct 2026", true],
    // Las 00:30 del 10 en Madrid son todavía las 22:30 del 9 en UTC.
    ["el día es el de Madrid", "2026-10-09T22:30:00Z", "2026-10-09T12:00:00Z", "Plazo hasta el 10 oct 2026", false],
  ])("%s", (_caso, fecha, ahora, texto, vencido) => {
    expect(plazoDe(fecha, new Date(ahora))).toEqual({ texto, vencido });
  });
});

describe("la fuente de la búsqueda", () => {
  // `tests/test_search_semantic_source.py` impide que estas claves y la búsqueda se separen.
  it("etiqueta y explica todas las fuentes, sin citar motores retirados", () => {
    const fuentes = ["filtros", "fts", "like", "rrf"];
    expect(Object.keys(SOURCE_LABELS).sort()).toEqual(fuentes);
    expect(Object.keys(SOURCE_HINTS).sort()).toEqual(fuentes);
    expect(fuentes.map((fuente) => sourceLabel(fuente))).toEqual(fuentes.map((fuente) => SOURCE_LABELS[fuente]));
    expect(fuentes.map((fuente) => sourceHint(fuente))).toEqual(fuentes.map((fuente) => SOURCE_HINTS[fuente]));
    expect(Object.values(SOURCE_LABELS).join(" ")).not.toMatch(/FAISS|FTS5/);
  });

  it("sin búsqueda no dice nada; una fuente desconocida sale tal cual y sin explicación", () => {
    for (const nada of [null, undefined, ""]) expect(sourceLabel(nada)).toBeNull();
    expect(sourceHint(null)).toBeNull();
    expect(sourceLabel("otro_motor")).toBe("otro_motor");
    expect(sourceHint("otro_motor")).toBeNull();
  });

  it("la búsqueda por texto no se explica como la falta de otra cosa", () => {
    expect(SOURCE_HINTS.fts).not.toMatch(/^Sin /);
    expect(SOURCE_HINTS.fts).toMatch(/pliegos/);
  });
});
