/**
 * Tests de la lógica de reglas de watchlist.
 *
 * `page.test.tsx` cubre el marcado; aquí van las reglas que el marcado no
 * enseña: que el formulario mande `null` donde el contrato pide `null` y que el
 * listado combinado no repita una licitación capturada por dos reglas a la vez.
 *
 * Cubre los tres módulos en que se partió el original al pasar de 300 líneas
 * —`use-watchlist-rules.ts` (formulario ↔ contrato), `watchlist-matches.ts`
 * (coincidencias) y `watchlist-rule-options.ts` (catálogos)— porque son un solo
 * criterio de aceptación: lo que se guarda es lo que el usuario eligió. Partir
 * la tabla de casos en tres ficheros la dispersaría sin aclarar nada.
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
  porPlazo,
  porPublicacion,
} from "../_hooks/watchlist-matches";
import {
  CCAA_FALLBACK,
  FREQ_LABEL,
  FREQ_OPTIONS,
  ccaaOptions,
  ccaaLabel,
} from "../_hooks/watchlist-rule-options";
import type { ApiRule, MatchItem, RuleFormState } from "../_hooks/watchlist-rule-types";

/* ── Fixtures ───────────────────────────────────────────────────────── */

function rule(over: Partial<ApiRule> & { id: number }): ApiRule {
  return {
    nombre: "SAP",
    keyword: "SAP",
    cpv: "72000000",
    min_importe: 50000,
    ccaa: "Madrid",
    frequency: "daily",
    active: true,
    ...over,
  } as ApiRule;
}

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
};

/**
 * Los criterios del panel de edición, todos a `null`. Se declara una vez porque
 * tres aserciones distintas comparan un cuerpo completo, y repetirlos habría
 * hecho que añadir un criterio nuevo fallara en tres sitios con el mismo motivo.
 */
const SIN_CRITERIOS_S4 = {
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
};

/* ── Formulario ↔ contrato ──────────────────────────────────────────── */

describe("ruleToFormState", () => {
  it("convierte los nulos del contrato en cadenas vacías del formulario", () => {
    const form = ruleToFormState(
      rule({ id: 1, keyword: null, cpv: null, min_importe: null, ccaa: null }),
    );
    expect(form).toEqual(EMPTY_FORM);
  });

  it("el importe mínimo viaja como texto al input numérico", () => {
    expect(ruleToFormState(rule({ id: 1, min_importe: 50000 })).min_importe).toBe("50000");
  });

  it("un importe mínimo de cero no se confunde con «sin importe»", () => {
    // `min_importe: 0` es un criterio válido; tratarlo como ausente lo perdería
    // al reabrir el panel de edición.
    expect(ruleToFormState(rule({ id: 1, min_importe: 0 })).min_importe).toBe("0");
  });
});

describe("formStateToBody", () => {
  it("los campos vacíos viajan como null, no como cadena vacía", () => {
    // El backend filtra por «campo presente»: `""` sería un criterio que no casa
    // con nada y dejaría la regla muda.
    expect(formStateToBody(EMPTY_FORM, true)).toEqual({
      nombre: null,
      keyword: null,
      cpv: null,
      min_importe: null,
      ccaa: null,
      frequency: "daily",
      active: true,
      ...SIN_CRITERIOS_S4,
    });
  });

  it("recorta los espacios de keyword y cpv", () => {
    const body = formStateToBody(
      { ...EMPTY_FORM, keyword: "  SAP  ", cpv: " 72000000 " },
      true,
    );
    expect(body.keyword).toBe("SAP");
    expect(body.cpv).toBe("72000000");
  });

  it("una keyword de solo espacios cuenta como ausente", () => {
    expect(formStateToBody({ ...EMPTY_FORM, keyword: "   " }, true).keyword).toBeNull();
  });

  it("el nombre por defecto es la keyword", () => {
    const body = formStateToBody({ ...EMPTY_FORM, keyword: "SAP" }, true);
    expect(body.nombre).toBe("SAP");
  });

  it("el importe mínimo se manda como número", () => {
    const body = formStateToBody({ ...EMPTY_FORM, min_importe: "1500.5" }, true);
    expect(body.min_importe).toBe(1500.5);
    expect(formStateToBody({ ...EMPTY_FORM, min_importe: "450.000" }, true).min_importe).toBe(450000);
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
    expect(nombreDeRegla({})).toBeNull();
  });
});

describe("ruleToBody", () => {
  it("reconstruye el cuerpo completo de una regla existente", () => {
    expect(ruleToBody(rule({ id: 9 }))).toEqual({
      nombre: "SAP",
      keyword: "SAP",
      cpv: "72000000",
      min_importe: 50000,
      ccaa: "Madrid",
      frequency: "daily",
      active: true,
      ...SIN_CRITERIOS_S4,
    });
  });

  it("los parches pisan al valor de la regla — es el toggle de activar", () => {
    expect(ruleToBody(rule({ id: 9 }), { active: false }).active).toBe(false);
  });

  it("ni pausar ni abrir y guardar pierden importe máximo, provincia o ventana", () => {
    const criterios = {
      max_importe: 500000,
      provincia: "Sevilla",
      cierre_desde: "2027-01-01",
      cierre_hasta: "2027-12-31",
    };
    const regla = rule({ id: 9, ...criterios });
    expect(ruleToBody(regla, { active: false })).toMatchObject(criterios);
    expect(formStateToBody(ruleToFormState(regla), true)).toMatchObject(criterios);
  });

  it("rellena los defaults que el contrato deja opcionales", () => {
    const parcial = { id: 3 } as ApiRule;
    const body = ruleToBody(parcial);
    expect(body.frequency).toBe("daily");
    expect(body.active).toBe(true);
    expect(body.keyword).toBeNull();
  });
});

describe("tieneCriterio", () => {
  // Es lo único que separa «guardar una regla» de «notificar el mercado
  // entero», y hasta el troceado no tenía prueba propia.
  it("un formulario vacío no filtra nada", () => {
    expect(tieneCriterio(EMPTY_FORM)).toBe(false);
  });

  it("un campo de solo espacios sigue siendo vacío", () => {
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
  ] as [keyof RuleFormState, string][])(
    "basta con %s para que la regla filtre",
    (campo, valor) => {
      expect(tieneCriterio({ ...EMPTY_FORM, [campo]: valor })).toBe(true);
    },
  );
});

/* ── Prefill desde la command palette ───────────────────────────────── */

describe("parsePrefill", () => {
  it("null sin parámetro", () => {
    expect(parsePrefill(null)).toBeNull();
    expect(parsePrefill("")).toBeNull();
  });

  it("decodifica el JSON de filtros", () => {
    expect(parsePrefill('{"q":"SAP","ccaa":"Madrid"}')).toEqual({
      q: "SAP",
      ccaa: "Madrid",
    });
  });

  it("un JSON roto no tumba la pantalla", () => {
    expect(parsePrefill("{no-es-json")).toBeNull();
  });
});

describe("prefillToFormState", () => {
  it("formulario vacío sin prefill", () => {
    expect(prefillToFormState(null)).toEqual(EMPTY_FORM);
  });

  it("traslada búsqueda e importe mínimo del ámbito", () => {
    const form = prefillToFormState({ q: "SAP", importe_min: "100000" });
    expect(form.keyword).toBe("SAP");
    expect(form.min_importe).toBe("100000");
    // En la URL el punto es decimal: al campo llega con coma, o serían miles.
    expect(prefillToFormState({ importe_max: "450.125" }).max_importe).toBe("450,125");
  });

  it("de varias CCAA del ámbito el formulario se queda con la primera", () => {
    // El ámbito global admite lista; el formulario de regla solo una.
    expect(prefillToFormState({ ccaa: "Madrid,Galicia" }).ccaa).toBe("Madrid");
  });

  it("ignora las claves del ámbito que la regla no tiene", () => {
    expect(prefillToFormState({ estado: "PUB", fuente: "placsp" })).toEqual(EMPTY_FORM);
  });

  it("la tecnología del ámbito sí llega a la regla (S4.4)", () => {
    // Antes se descartaba porque la regla no tenía dónde ponerla; ahora la
    // tiene, y perderla haría que la regla naciera más ancha que lo que el
    // usuario estaba mirando cuando pulsó «crear regla».
    expect(prefillToFormState({ tecnologia: "SAP,SALESFORCE" }).tecnologia).toBe("SAP");
  });

  it("«en plazo» llega como cero días de margen, que no es un campo vacío", () => {
    const form = prefillToFormState({ q: "SAP", plazo_min_dias: "0" });
    expect(form.plazo_min_dias).toBe("0");
    expect(formStateToBody(form, true).plazo_min_dias).toBe(0);
  });

  it("el órgano y el procedimiento del Investigador llegan sin trocear", () => {
    // Un nombre de órgano puede llevar comas: el Investigador ya manda uno solo.
    const form = prefillToFormState({ organo: "Ayuntamiento de Valencia, Distrito 3", procedimiento: "6" });
    expect(form.organo).toBe("Ayuntamiento de Valencia, Distrito 3");
    expect(form.procedimiento).toBe("6");
  });
});

/* ── Opciones de CCAA ───────────────────────────────────────────────── */

describe("ccaaOptions", () => {
  it("cae al fallback local cuando meta no responde", () => {
    expect(ccaaOptions(undefined)).toBe(CCAA_FALLBACK);
    expect(ccaaOptions([])).toBe(CCAA_FALLBACK);
  });

  it("usa las del servidor con «Todas» delante", () => {
    expect(ccaaOptions(["Madrid", "Galicia"])).toEqual([
      "__all__",
      "Madrid",
      "Galicia",
    ]);
  });

  it("el fallback se enseña con tilde sin cambiar el valor que viaja al filtro", () => {
    expect(ccaaLabel("__all__")).toBe("Todas");
    expect(ccaaLabel("Andalucia")).toBe("Andalucía");
    expect(ccaaLabel("Cataluna")).toBe("Cataluña");
    expect(ccaaLabel("Castilla y Leon")).toBe("Castilla y León");
    expect(ccaaLabel("Pais Vasco")).toBe("País Vasco");
    expect(ccaaLabel("Madrid")).toBe("Madrid");
    expect(CCAA_FALLBACK).toContain("Andalucia");
  });

  it("el fallback ya trae la opción «todas»", () => {
    expect(CCAA_FALLBACK[0]).toBe("__all__");
  });
});

describe("opciones de frecuencia", () => {
  it("las tres del contrato, con etiqueta para cada una", () => {
    expect(FREQ_OPTIONS.map((f) => f.value)).toEqual(["immediate", "daily", "weekly"]);
    for (const { value, label } of FREQ_OPTIONS) {
      expect(FREQ_LABEL[value]).toBe(label);
    }
  });
});

/* ── Reglas activas y coincidencias combinadas ──────────────────────── */

describe("activeRulesOf", () => {
  it("lista vacía mientras las reglas no han cargado", () => {
    expect(activeRulesOf(undefined)).toEqual([]);
  });

  it("descarta las desactivadas", () => {
    const activas = activeRulesOf([
      rule({ id: 1, active: true }),
      rule({ id: 2, active: false }),
    ]);
    expect(activas.map((r) => r.id)).toEqual([1]);
  });
});

describe("formatMatchCount", () => {
  it("por debajo del tope se enseña el número exacto", () => {
    expect(formatMatchCount(0)).toBe("0");
    expect(formatMatchCount(999)).toBe("999");
  });

  it("en el tope el conteo solo significa «al menos tantas»", () => {
    // El backend cuenta sobre un subselect con LIMIT (`MATCH_COUNT_CAP` en
    // `db/repositories/watchlist_rules.py`): pintar «1000» exacto sería
    // inventar un denominador que nadie midió (ADR-014).
    expect(formatMatchCount(MATCH_COUNT_CAP)).toBe("999+");
    expect(formatMatchCount(MATCH_COUNT_CAP + 500)).toBe("999+");
  });
});

describe("dedupeMatches", () => {
  // El contrato declara `id_externo` obligatorio, pero el deduplicado mantiene
  // la cadena de fallbacks por si una fuente lo omite: es ese camino defensivo
  // el que se ejercita aquí, de ahí el cast.
  const match = (over: Record<string, unknown>) => over as unknown as MatchItem;

  it("una licitación capturada por dos reglas aparece una vez", () => {
    const result = dedupeMatches([
      [match({ id_externo: "X1", titulo: "Obras" })],
      [match({ id_externo: "X1", titulo: "Obras" })],
    ]);
    expect(result).toHaveLength(1);
  });

  it("conserva la primera coincidencia, no la última", () => {
    const result = dedupeMatches([
      [match({ id_externo: "X1", titulo: "Primera" })],
      [match({ id_externo: "X1", titulo: "Segunda" })],
    ]);
    expect(result[0].titulo).toBe("Primera");
  });

  it("sin id_externo deduplica por título", () => {
    const result = dedupeMatches([
      [match({ id_externo: null, titulo: "Obras" })],
      [match({ id_externo: null, titulo: "Obras" })],
      [match({ id_externo: null, titulo: "Otra" })],
    ]);
    expect(result).toHaveLength(2);
  });

  it("sin id ni título no fusiona elementos distintos", () => {
    const result = dedupeMatches([
      [match({ id_externo: null, titulo: null, importe: 1 })],
      [match({ id_externo: null, titulo: null, importe: 2 })],
    ]);
    expect(result).toHaveLength(2);
  });

  it("mantiene el orden de llegada de las reglas", () => {
    const result = dedupeMatches([
      [match({ id_externo: "A" }), match({ id_externo: "B" })],
      [match({ id_externo: "C" })],
    ]);
    expect(result.map((m) => m.id_externo)).toEqual(["A", "B", "C"]);
  });

  it("guarda todas las reglas que trajeron cada resultado", () => {
    const [a, b] = [match({ id_externo: "A" }), match({ id_externo: "B" })];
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
      .sort((a, b) => porPlazo(a, b, AHORA));
    expect(orden.map((x) => x.fecha_limite)).toEqual(["2026-02-03", "2026-03-01", null, "2026-01-30", "2026-01-01"]);
  });

  it("por publicación: lo último primero y sin fecha al final", () => {
    const orden = [null, "2026-01-01", "2026-01-09"].map((fecha_publicacion) => ({ fecha_publicacion }));
    expect(orden.sort(porPublicacion).map((x) => x.fecha_publicacion)).toEqual(["2026-01-09", "2026-01-01", null]);
  });

  it("es nueva durante una semana; sin fecha de publicación no se sabe", () => {
    expect(esNueva("2026-01-28", AHORA)).toBe(true);
    expect(esNueva("2026-01-20", AHORA)).toBe(false);
    expect(esNueva(null, AHORA)).toBe(false);
  });
});
