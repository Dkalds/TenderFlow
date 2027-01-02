/**
 * Las reglas que el marcado no enseña: que el formulario mande `null` donde el
 * contrato pide `null` y que el listado combinado no repita una licitación.
 * Cubre `use-watchlist-rules.ts`, `watchlist-matches.ts` y `watchlist-rule-options.ts`.
 */
import { describe, it, expect } from "vitest";
import {
  formStateToBody,
  nombreDeRegla,
  parsePrefill,
  prefillToFormState,
  ruleToBody,
  ruleToFormState,
  tieneCriterio,
} from "../_hooks/use-watchlist-rules";
import {
  MATCH_COUNT_CAP,
  activeRulesOf,
  dedupeMatches,
  esNueva,
  formatMatchCount,
  llegoTarde,
  porPlazo,
  porReciente,
} from "../_hooks/watchlist-matches";
import { CCAA_FALLBACK, ccaaOptions, ccaaLabel } from "../_hooks/watchlist-rule-options";
import type { ApiRule, MatchItem, RuleFormState } from "../_hooks/watchlist-rule-types";
import { regla as rule } from "./regla";

const EMPTY_FORM: RuleFormState = {
  keyword: "",
  cpv: "",
  min_importe: "",
  ccaa: "",
  frequency: "daily",
  tecnologia: "",
  organo: "",
  procedimiento: "",
  tipo_contrato: "",
  banda_min: "",
  plazo_min_dias: "",
  max_importe: "",
  provincia: "",
  cierre_desde: "",
  cierre_hasta: "",
  max_ofertas_esperadas: "",
  solo_relanzadas: false,
};

const CUERPO_VACIO = {
  nombre: null,
  keyword: null,
  cpv: null,
  min_importe: null,
  ccaa: null,
  frequency: "daily",
  active: true,
  tecnologia: null,
  organo: null,
  procedimiento: null,
  tipo_contrato: null,
  banda_min: null,
  plazo_min_dias: null,
  max_importe: null,
  provincia: null,
  cierre_desde: null,
  cierre_hasta: null,
  max_ofertas_esperadas: null,
  solo_relanzadas: false,
};

describe("ruleToFormState", () => {
  it("convierte los nulos del contrato en cadenas vacías del formulario", () => {
    expect(ruleToFormState(rule({ keyword: null, cpv: null, min_importe: null, ccaa: null }))).toEqual(EMPTY_FORM);
  });

  it("el importe mínimo viaja como texto, y un cero no se confunde con «sin importe»", () => {
    expect(ruleToFormState(rule({ min_importe: 50000 })).min_importe).toBe("50000");
    expect(ruleToFormState(rule({ min_importe: 0 })).min_importe).toBe("0");
  });
});

describe("formStateToBody", () => {
  const cuerpo = (over: Partial<RuleFormState>) => formStateToBody({ ...EMPTY_FORM, ...over }, true);

  it("los campos vacíos viajan como null, no como cadena vacía", () => {
    // El backend filtra por «campo presente»: `""` sería un criterio que no casa con nada.
    expect(cuerpo({})).toEqual(CUERPO_VACIO);
    expect(cuerpo({ keyword: "   " }).keyword).toBeNull();
  });

  it("recorta los espacios de keyword y cpv, y el nombre por defecto es la keyword", () => {
    expect(cuerpo({ keyword: "  SAP  ", cpv: " 72000000 " })).toMatchObject({
      nombre: "SAP",
      keyword: "SAP",
      cpv: "72000000",
    });
  });

  it("el importe mínimo se manda como número", () => {
    expect(cuerpo({ min_importe: "1500.5" }).min_importe).toBe(1500.5);
    expect(cuerpo({ min_importe: "450.000" }).min_importe).toBe(450000);
  });

  it("propaga el estado activo recibido", () => {
    expect(formStateToBody(EMPTY_FORM, false).active).toBe(false);
  });
});

describe("nombreDeRegla", () => {
  it("el nombre guardado manda, salvo que sea el código de su tecnología", () => {
    expect(nombreDeRegla({ nombre: "Mi regla", keyword: "SAP" })).toBe("Mi regla");
    expect(nombreDeRegla({ nombre: "CLOUD_INFRA", tecnologia: "CLOUD_INFRA" })).toBe("Infraestructura, cloud y redes");
    // «ERP» escrita a mano es una palabra clave, no el código ERP.
    expect(nombreDeRegla({ nombre: "ERP", keyword: "ERP" })).toBe("ERP");
  });

  it("sin nombre cae al primer criterio que se lea, o a nada", () => {
    expect(nombreDeRegla({ cpv: "72" })).toBe("CPV 72");
    expect(nombreDeRegla({ ccaa: "Aragon" })).toBe("Aragón");
    // La provincia dice más que su comunidad.
    expect(nombreDeRegla({ ccaa: "Aragon", provincia: "Teruel" })).toBe("Teruel");
    expect(nombreDeRegla({ solo_relanzadas: true })).toBe("Parece que vuelven a salir");
    expect(nombreDeRegla({})).toBeNull();
  });
});

describe("ruleToBody", () => {
  it("reconstruye el cuerpo completo de una regla existente, con los parches encima", () => {
    const completo = {
      ...CUERPO_VACIO,
      nombre: "SAP",
      keyword: "SAP",
      cpv: "72000000",
      min_importe: 50000,
      ccaa: "Madrid",
    };
    expect(ruleToBody(rule())).toEqual(completo);
    expect(ruleToBody(rule(), { active: false })).toEqual({ ...completo, active: false });
  });

  it("ni pausar ni abrir y guardar pierden importe máximo, provincia, ventana o segunda convocatoria", () => {
    const criterios = {
      max_importe: 500000,
      provincia: "Sevilla",
      cierre_desde: "2027-01-01",
      cierre_hasta: "2027-12-31",
      solo_relanzadas: true,
    };
    expect(ruleToBody(rule(criterios), { active: false })).toMatchObject(criterios);
    expect(formStateToBody(ruleToFormState(rule(criterios)), true)).toMatchObject(criterios);
  });

  it("rellena los defaults que el contrato deja opcionales", () => {
    expect(ruleToBody({ id: 3 } as ApiRule)).toEqual(CUERPO_VACIO);
  });
});

// Es lo único que separa «guardar una regla» de «notificar el mercado entero».
describe("tieneCriterio", () => {
  it("un formulario vacío, o con solo espacios, no filtra nada", () => {
    expect(tieneCriterio(EMPTY_FORM)).toBe(false);
    expect(tieneCriterio({ ...EMPTY_FORM, keyword: "   ", organo: "  " })).toBe(false);
  });

  it.each([
    ["keyword", "SAP"],
    ["cpv", "72000000"],
    ["min_importe", "50000"],
    ["ccaa", "Madrid"],
    ["tecnologia", "SAP"],
    ["organo", "Ayuntamiento"],
    ["procedimiento", "1"],
    ["tipo_contrato", "2"],
    ["banda_min", "Caliente"],
    ["plazo_min_dias", "15"],
    ["max_importe", "500000"],
    ["provincia", "Sevilla"],
    ["cierre_desde", "2027-01-01"],
    ["cierre_hasta", "2027-12-31"],
    ["max_ofertas_esperadas", "2"],
    ["solo_relanzadas", true],
  ] as [keyof RuleFormState, string | boolean][])("basta con %s para que la regla filtre", (campo, valor) => {
    expect(tieneCriterio({ ...EMPTY_FORM, [campo]: valor })).toBe(true);
  });
});

describe("parsePrefill", () => {
  it.each([
    ["sin parámetro", null, null],
    ["con el parámetro vacío", "", null],
    ["un JSON roto no tumba la pantalla", "{no-es-json", null],
    ["decodifica el JSON de filtros", '{"q":"SAP","ccaa":"Madrid"}', { q: "SAP", ccaa: "Madrid" }],
  ])("%s", (_caso, texto, esperado) => {
    expect(parsePrefill(texto)).toEqual(esperado);
  });
});

describe("prefillToFormState", () => {
  it.each<[string, Record<string, string> | null, Partial<RuleFormState>]>([
    ["formulario vacío sin prefill", null, {}],
    ["la búsqueda es la palabra clave", { q: "SAP" }, { keyword: "SAP" }],
    ["traslada el importe mínimo", { importe_min: "100000" }, { min_importe: "100000" }],
    // En la URL el punto es decimal: al campo llega con coma, o serían miles.
    ["el decimal del importe máximo llega con coma", { importe_max: "450.125" }, { max_importe: "450,125" }],
    ["de varias CCAA se queda con la primera", { ccaa: "Madrid,Galicia" }, { ccaa: "Madrid" }],
    ["de varias tecnologías, con la primera", { tecnologia: "SAP,SALESFORCE" }, { tecnologia: "SAP" }],
    ["ignora las claves que la regla no tiene", { estado: "PUB", fuente: "placsp" }, {}],
    ["un órgano con comas llega entero", { organo: "Valencia, Distrito 3" }, { organo: "Valencia, Distrito 3" }],
    ["traslada el procedimiento", { procedimiento: "6" }, { procedimiento: "6" }],
    ["la poca competencia de Licitaciones", { ofertas_max: "2" }, { max_ofertas_esperadas: "2" }],
  ])("%s", (_caso, prefill, esperado) => {
    expect(prefillToFormState(prefill)).toEqual({ ...EMPTY_FORM, ...esperado });
  });

  it("«en plazo» llega como cero días de margen, que no es un campo vacío", () => {
    const form = prefillToFormState({ plazo_min_dias: "0" });
    expect(form.plazo_min_dias).toBe("0");
    expect(formStateToBody(form, true).plazo_min_dias).toBe(0);
  });
});

describe("ccaaOptions", () => {
  it("usa las del servidor si llegaron; si no, el fallback local", () => {
    expect(ccaaOptions(undefined)).toBe(CCAA_FALLBACK);
    expect(ccaaOptions([])).toBe(CCAA_FALLBACK);
    expect(ccaaOptions(["Madrid", "Galicia"])).toEqual(["Madrid", "Galicia"]);
  });

  it("el fallback se enseña con tilde sin cambiar el valor que viaja al filtro", () => {
    expect(ccaaLabel("Andalucia")).toBe("Andalucía");
    expect(ccaaLabel("Cataluna")).toBe("Cataluña");
    expect(ccaaLabel("Castilla y Leon")).toBe("Castilla y León");
    expect(ccaaLabel("Pais Vasco")).toBe("País Vasco");
    expect(ccaaLabel("Madrid")).toBe("Madrid");
    expect(CCAA_FALLBACK).toContain("Andalucia");
  });
});

describe("activeRulesOf", () => {
  it("descarta las desactivadas, y es una lista vacía mientras no han cargado", () => {
    expect(activeRulesOf([rule({ id: 1 }), rule({ id: 2, active: false })]).map((r) => r.id)).toEqual([1]);
    expect(activeRulesOf(undefined)).toEqual([]);
  });
});

describe("formatMatchCount", () => {
  // El backend cuenta sobre un subselect con LIMIT: pintar «1000» exacto sería
  // inventar un denominador que nadie midió (ADR-014).
  it.each([
    [0, "0"],
    [999, "999"],
    [MATCH_COUNT_CAP, "999+"],
    [MATCH_COUNT_CAP + 500, "999+"],
  ])("%i se enseña como %s", (n, texto) => {
    expect(formatMatchCount(n)).toBe(texto);
  });
});

describe("dedupeMatches", () => {
  // El contrato declara `id_externo` obligatorio; el cast ejercita el camino
  // defensivo por si una fuente lo omite.
  const match = (over: Record<string, unknown>) => over as unknown as MatchItem;
  const [a, b] = [match({ id_externo: "A" }), match({ id_externo: "B" })];

  it("una licitación capturada por dos reglas aparece una vez, con la primera coincidencia", () => {
    const result = dedupeMatches([
      [match({ id_externo: "X1", titulo: "Primera" })],
      [match({ id_externo: "X1", titulo: "Segunda" })],
    ]);
    expect(result.map((m) => m.titulo)).toEqual(["Primera"]);
  });

  it("sin id_externo deduplica por título", () => {
    const sinId = (titulo: string) => [match({ id_externo: null, titulo })];
    expect(dedupeMatches([sinId("Obras"), sinId("Obras"), sinId("Otra")])).toHaveLength(2);
  });

  it("sin id ni título no fusiona elementos distintos", () => {
    const anonimo = (importe: number) => [match({ id_externo: null, titulo: null, importe })];
    expect(dedupeMatches([anonimo(1), anonimo(2)])).toHaveLength(2);
  });

  it("mantiene el orden de llegada de las reglas", () => {
    expect(dedupeMatches([[a, b], [match({ id_externo: "C" })]]).map((m) => m.id_externo)).toEqual(["A", "B", "C"]);
  });

  it("guarda todas las reglas que trajeron cada resultado", () => {
    expect(dedupeMatches([[a, b], [a]], [7, 9]).map((m) => m.reglas)).toEqual([[7, 9], [7]]);
  });

  it("vacío sin reglas activas", () => {
    expect(dedupeMatches([])).toEqual([]);
    expect(dedupeMatches([[], []])).toEqual([]);
  });
});

describe("orden y novedad de los resultados", () => {
  const AHORA = new Date("2026-02-01T10:00:00Z").getTime();

  it("por plazo: lo vivo, lo que no tiene fecha y lo vencido, cada uno por cercanía", () => {
    const orden = ["2026-01-01", null, "2026-03-01", "2026-01-30", "2026-02-03"]
      .map((fecha_limite) => ({ fecha_limite }))
      .sort((x, y) => porPlazo(x, y, AHORA));
    expect(orden.map((x) => x.fecha_limite)).toEqual(["2026-02-03", "2026-03-01", null, "2026-01-30", "2026-01-01"]);
  });

  it("más recientes: lo último primero, lo que llegó tarde por su llegada y sin fecha al final", () => {
    const TARDE = { fecha_publicacion: "2025-12-01", primera_extraccion: "2026-01-31T09:00:00Z" };
    const orden = [null, "2026-01-01", "2026-01-30"].map((fecha_publicacion) => ({
      fecha_publicacion,
      primera_extraccion: null,
    }));
    expect([...orden, TARDE].sort((x, y) => porReciente(x, y, AHORA)).map((x) => x.fecha_publicacion)).toEqual([
      "2025-12-01",
      "2026-01-30",
      "2026-01-01",
      null,
    ]);
  });

  it.each([
    { publicada: "2026-01-28", llegada: "2026-01-28T09:00:00Z", nueva: true, tarde: false },
    { publicada: "2026-01-20", llegada: "2026-01-20T09:00:00Z", nueva: false, tarde: false },
    // Publicada hace semanas y recogida ayer: el aviso sale ayer, y aquí también es nueva.
    { publicada: "2026-01-05", llegada: "2026-01-31T09:00:00Z", nueva: true, tarde: true },
    { publicada: null, llegada: "2026-01-31T09:00:00Z", nueva: true, tarde: true },
    { publicada: null, llegada: null, nueva: false, tarde: false },
  ])("publicada $publicada y llegada $llegada, ¿es nueva? $nueva", ({ publicada, llegada, nueva, tarde }) => {
    const fechas = { fecha_publicacion: publicada, primera_extraccion: llegada };
    expect([esNueva(fechas, AHORA), llegoTarde(fechas, AHORA)]).toEqual([nueva, tarde]);
  });
});
