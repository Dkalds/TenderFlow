/**
 * Registro de claves de React Query: los invariantes que hacen que la caché
 * sirva el dato correcto. TypeScript no compara claves entre ficheros.
 *
 * El registro se recorre desde los exports del módulo, así que una clave nueva
 * entra sola; las que reciben argumentos necesitan además su muestra.
 */
import { QueryClient, hashKey } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import * as k from "@/lib/query-keys";

type Clave = readonly unknown[];
type Fabrica = { readonly [campo: string]: Nodo };
type Nodo = Clave | ((...args: never[]) => Clave) | Fabrica;

/** Una fábrica con dos o más juegos de argumentos que tienen que dar claves distintas. */
function muestra<A extends unknown[]>(
  fabrica: (...args: A) => Clave,
  a: NoInfer<A>,
  b: NoInfer<A>,
  ...otros: NoInfer<A>[]
) {
  return [fabrica, () => [a, b, ...otros].map((args) => fabrica(...args))] as const;
}

// Donde la clave lleva la organización, un juego cambia sólo eso: sin ella, cambiar
// de equipo serviría desde la caché los datos del anterior.
const MUESTRAS = new Map<unknown, () => Clave[]>([
  muestra(k.licitacionKeys.detail, ["ES-1"], ["ES-2"]),
  muestra(k.licitacionKeys.similares, ["ES-1", 5], ["ES-1", 10], ["ES-2", 5]),
  muestra(k.licitacionKeys.checklist, ["ES-1"], ["ES-2"]),
  muestra(k.licitacionKeys.historialPropio, ["ES-1"], ["ES-2"]),
  muestra(k.licitacionKeys.marco, ["ES-1"], ["ES-2"]),
  muestra(k.licitacionesKeys.list, [{ q: "obras" }], [{ q: "software" }]),
  muestra(k.licitacionesKeys.cierres, [{ cierre_desde: "2026-12-31" }], [{ cierre_desde: "2027-01-01" }]),
  muestra(k.licitacionesKeys.enAmbito, ["ids=ES-1"], ["ids=ES-2"]),
  muestra(k.licitacionesKeys.enPlazoConTexto, ["q=erp"], ["q=sap"]),
  muestra(k.documentosKeys.byLicitacion, ["ES-1"], ["ES-2"]),
  muestra(k.documentosKeys.cambios, ["ES-1"], ["ES-2"]),
  muestra(k.bibliotecaKeys.lista, [1], [2]),
  muestra(k.eventosKeys.byLicitacion, ["ES-1"], ["ES-2"]),
  muestra(k.tecnologiasKeys.byLicitacion, ["ES-1"], ["ES-2"]),
  muestra(k.prediccionKeys.baja, ["ES-1"], ["ES-2"]),
  muestra(k.prediccionKeys.escenarios, ["ES-1"], [null]),
  muestra(k.fichaKeys.detail, ["ES-1"], ["ES-2"]),
  muestra(k.fichaKeys.estado, ["ES-1"], ["ES-2"]),
  muestra(k.simuladorKeys.detail, ["LIC-1", [0.12], 0.18], ["LIC-1", [0.13], 0.18]),
  muestra(k.paginaKeys.detail, ["LIC-1", 7, 3, 10, 20], ["LIC-1", 7, 4, 10, 20]),
  muestra(k.guionKeys.detail, ["LIC-1"], ["LIC-2"]),
  // El orden de las columnas que eligió el usuario también es la petición.
  muestra(k.comparacionKeys.fichas, [["A", "B"]], [["A", "C"]], [["B", "A"]]),
  muestra(k.analyticsKeys.overview, [{ desde: "2026-01-01" }], [{ desde: "2026-02-01" }]),
  muestra(k.radarKeys.scoringBatch, [1, ["ES-1"]], [2, ["ES-1"]], [1, ["ES-1"], "SAP"]),
  muestra(k.analyticsKeys.desdeUltimaVisita, [21], [null]),
  muestra(
    k.radarKeys.scopedScoring,
    [1, "SAP"],
    [2, "SAP"],
    [1, "SAP", false, false, true],
    [1, "SAP", false, false, false, true],
  ),
  muestra(
    k.radarKeys.porIds,
    ["dismissed-tenders", 1, ["ES-1"]],
    ["followed-tenders", 1, ["ES-1"]],
    ["dismissed-tenders", 2, ["ES-1"]],
    ["dismissed-tenders", 1, ["ES-1"], "SAP"],
  ),
  muestra(k.radarKeys.enPlazo, [1], [2]),
  muestra(k.radarKeys.descartes, [1], [2]),
  muestra(k.radarKeys.proximas, [5], [10]),
  muestra(k.investigadorKeys.busqueda, [{ q: "sap", top_k: 10 }], [{ q: "sap", top_k: 20 }]),
  muestra(k.investigadorKeys.pregunta, [{ frase: "SAP" }], [{ frase: "SAP", anteriores: ["Oracle"] }]),
  muestra(k.watchlistKeys.combined, [1, "1,2"], [1, "1,3"], [2, "1,2"]),
  // La misma regla vista desde otra organización es otra consulta.
  muestra(k.watchlistKeys.reglasDe, [1], [2]),
  muestra(k.watchlistKeys.previaDeFrase, [1, "SAP"], [1, "Oracle"], [2, "SAP"]),
  muestra(k.watchlistKeys.vencimientos, [1], [2]),
  muestra(k.followKeys.lista, ["cpv", "seguir"], ["empresa", "seguir"]),
  muestra(k.avisosKeys.pagina, [7, "todas", 8, 0], [8, "todas", 8, 0]),
  muestra(k.empresasKeys.list, ["acme"], ["globex"]),
  muestra(k.empresasKeys.detail, [7], [8]),
  muestra(k.empresasKeys.perfil, [7], [8]),
  muestra(k.competitiveKeys.companyProfile, [7, "organization_id=1"], [7, "organization_id=2"]),
  muestra(k.competitiveKeys.companyAwards, [7, "limit=20"], [7, { limit: "20" }]),
  muestra(k.competitiveKeys.contraMi, ["42", 21, 24], ["42", 21, 12], ["42", 22, 24]),
  muestra(k.competitiveKeys.partners, ["72", "Madrid", 5], ["72", null, 5]),
  // La respuesta saca de los rivales a la organización que mira.
  muestra(k.competitiveKeys.competenciaEsperada, ["ES-1", 21], ["ES-1", null]),
  muestra(k.competitiveKeys.watchlistMovimientos, [30], [7]),
  muestra(k.competitiveKeys.hhi, ["cpv", 5], ["organo", 5]),
  muestra(k.competitiveKeys.cuota, [{ cpv: "72" }], [{ cpv: "48" }]),
  muestra(k.competitiveKeys.bajas, [{ group_by: "organo" }], [{ group_by: "cpv" }]),
  muestra(k.competitiveKeys.bajaReferencia, [{ cpv: "72" }], [{ cpv: "48" }]),
  muestra(k.searchKeys.global, ["indra", 21], ["indra", null]),
  muestra(k.pursuitKeys.list, [{ estado: "abierto" }], [{ estado: "ganado" }]),
  muestra(k.pursuitKeys.licitaciones, [21], [null]),
  muestra(k.pursuitKeys.detail, ["7"], ["8"]),
  muestra(k.pursuitKeys.metricsPeriodo, [21, null, null], [21, "2026-01-01", null], [22, null, null]),
  muestra(k.pursuitKeys.checklist, [7], [8]),
  muestra(k.pursuitKeys.goNoGo, [7], [8]),
  muestra(k.pursuitKeys.tasks, [7], [8]),
  muestra(k.pursuitKeys.enlacesCompartidos, [7], [8]),
  muestra(k.pursuitKeys.adjuntos, [7], [8]),
  muestra(k.pursuitKeys.costes, [7], [8]),
  muestra(k.pursuitKeys.documentosKit, [7], [8]),
  muestra(k.pursuitKeys.miBaja, [21], [null]),
  muestra(k.pursuitKeys.direccion, [21], [null]),
  muestra(k.pursuitKeys.direccionCarga, [21], [null]),
  muestra(k.pursuitKeys.pulso, [21], [22]),
  muestra(k.pursuitKeys.actividad, [21, null], [21, 7], [22, null]),
  muestra(k.pursuitKeys.kits, [7], [8]),
  muestra(k.pursuitKeys.kit, [7, 21], [7, 22]),
  muestra(k.pursuitKeys.controlOferta, [7, 21], [7, 22]),
  muestra(k.pursuitKeys.preguntas, [7, 21], [7, 22]),
  muestra(k.pursuitKeys.cartera, [21], [null]),
  muestra(k.pursuitKeys.carteraResumen, [21], [null]),
  muestra(k.pursuitKeys.carteraEventos, [3, 21], [4, 21], [3, 22]),
  muestra(k.pursuitKeys.carteraObligaciones, [3, 21], [4, 21], [3, 22]),
  muestra(k.cuentaKeys.lista, [21], [null]),
  muestra(k.cuentaKeys.resumen, [21], [22]),
  muestra(k.cuentaKeys.fichaOrgano, [21, { organo: "Renfe" }], [22, { organo: "Renfe" }], [21, { cuentaId: 7 }]),
  muestra(k.cuentaKeys.buscarOrganos, [21, "soria"], [21, "segovia"], [22, "soria"]),
  muestra(k.organoKeys.contratacion, ["Renfe"], ["Aena"]),
  muestra(k.etiquetaKeys.lista, [21], [22]),
  muestra(k.etiquetaKeys.porObjeto, [21, "oportunidad", ["7"]], [21, "oportunidad", ["8"]], [22, "oportunidad", ["7"]]),
  muestra(k.pursuitCommentKeys.thread, [7], [8]),
  muestra(k.organizationKeys.members, [1], [2]),
  muestra(k.organizationKeys.settings, [1], [null]),
  muestra(k.organizationKeys.plantillaTareas, [1], [2]),
  muestra(k.organizationKeys.nifs, [1], [2]),
  muestra(k.organizationKeys.capabilities, [1], [2]),
  muestra(k.organizationKeys.alcance, [1], [2]),
  muestra(k.perfilKeys.preview, [1, "{}"], [2, "{}"]),
  // El cuerpo ya lleva la organización.
  muestra(k.perfilKeys.encaje, ['{"organization_id":1}', "ES-1"], ['{"organization_id":2}', "ES-1"], ["{}", "ES-2"]),
  muestra(k.perfilKeys.repaso, [1], [2]),
  muestra(k.perfilKeys.propuesta, [7], [8]),
  muestra(k.perfilKeys.empresas, ["indra"], ["ibermatica"]),
  muestra(k.feedbackKeys.queue, ["uncertainty"], ["random"]),
  muestra(k.webhookKeys.deEquipo, [3], [4]),
  muestra(k.webhookKeys.deliveries, [3], [null]),
  muestra(k.adminKeys.solicitudes.vista, ["pendiente"], ["historico"]),
  muestra(k.adminKeys.dlq.estado, ["abiertas"], ["agotadas"]),
  muestra(k.adminKeys.votosAsistente, [30], [7]),
  muestra(k.adminKeys.fichaUsuario, [7], [8]),
  muestra(k.adminKeys.avisoDeExpediente, [7, "ES-1"], [7, "ES-2"], [8, "ES-1"]),
  muestra(k.adminKeys.clientErrors, ["api"], ["navegador"]),
  muestra(k.adminKeys.expediente, ["ES-1"], ["ES-2"]),
  muestra(k.renovacionesKeys.lista, [6, { cpv: "72" }], [12, { cpv: "72" }]),
  muestra(k.renovacionesKeys.resumen, [6, { cpv: "72" }], [6, {}]),
  muestra(k.gobiernoOrgKeys.pesosGoNoGo, [21], [22]),
  muestra(k.gobiernoOrgKeys.efectoGoNoGo, [21, "a"], [21, "b"], [22, "a"]),
  muestra(k.reportScheduleKeys.vistaPrevia, [21], [22]),
  muestra(k.gobiernoOrgKeys.auditoria, [21, "2026-10-01", null], [21, "2026-11-01", null], [22, "2026-10-01", null]),
  muestra(k.reportScheduleKeys.detail, [21], [22]),
]);

interface Miembro {
  /** Fábrica que la declara; `adminKeys.dlq` es una sub-fábrica de `adminKeys`. */
  readonly fabrica: string;
  readonly nombre: string;
  readonly clave: Clave;
  /** La raíz `all` de su fábrica, cuando la declara. */
  readonly raiz?: Clave;
}

const PARAMETRIZADAS: { nombre: string; claves?: () => Clave[] }[] = [];
const esClave = (nodo: Nodo): nodo is Clave => Array.isArray(nodo);

function miembrosDe(fabrica: string, campos: Fabrica): Miembro[] {
  const raiz = campos.all as Clave | undefined;
  return Object.entries(campos).flatMap(([campo, nodo]) => {
    const nombre = `${fabrica}.${campo}`;
    if (esClave(nodo)) return [{ fabrica, nombre, clave: nodo, raiz }];
    if (typeof nodo !== "function") return miembrosDe(nombre, nodo);
    const claves = MUESTRAS.get(nodo);
    PARAMETRIZADAS.push({ nombre, claves });
    return claves ? [{ fabrica, nombre, clave: claves()[0], raiz }] : [];
  });
}

const TODAS = Object.entries(k).flatMap(([nombre, fabrica]) => miembrosDe(nombre, fabrica));

/** Una caché real con una entrada por clave, para preguntarle a React Query. */
function cacheCon(claves: readonly Clave[]): QueryClient {
  const client = new QueryClient();
  for (const clave of claves) client.setQueryData(clave, null);
  return client;
}

describe("una clave, un recurso", () => {
  it("no hay dos entradas del registro que produzcan la misma clave", () => {
    // React Query cachea por clave, no por función: la segunda `queryFn` se
    // colaría en la entrada de la primera.
    const porClave = Map.groupBy(TODAS, ({ clave }) => hashKey(clave));
    const duplicadas = [...porClave.values()].filter((iguales) => iguales.length > 1);
    expect(duplicadas.map((iguales) => iguales.map(({ nombre }) => nombre))).toEqual([]);
  });

  it("ninguna clave es prefijo de la de otro recurso", () => {
    // `invalidateQueries` de A tiraría la caché de B. Dentro de una fábrica (y
    // de sus sub-fábricas) el prefijo es deliberado: es lo que hace útil a `all`.
    const emparentadas = (a: string, b: string) => `${a}.`.startsWith(`${b}.`) || `${b}.`.startsWith(`${a}.`);
    const cruces = TODAS.flatMap((a) =>
      TODAS.filter(
        (b) => !emparentadas(a.fabrica, b.fabrica) && hashKey(b.clave.slice(0, a.clave.length)) === hashKey(a.clave),
      ).map((b) => `${a.nombre} ⊑ ${b.nombre}`),
    );
    expect(cruces).toEqual([]);
  });

  it("cada fábrica ocupa un primer segmento propio", () => {
    const porSegmento = Map.groupBy(TODAS, ({ clave }) => clave[0]);
    const conflictos = [...porSegmento]
      .map(([segmento, miembros]) => [segmento, ...new Set(miembros.map((m) => m.fabrica.split(".")[0]))])
      .filter(([, ...fabricas]) => fabricas.length > 1);
    expect(conflictos).toEqual([]);
  });
});

describe("las fábricas parametrizadas", () => {
  it.each(PARAMETRIZADAS)("$nombre es estable con el mismo argumento y distingue los distintos", ({ claves }) => {
    expect(claves, "falta su entrada en MUESTRAS").toBeDefined();
    const [una, otra] = [claves!().map(hashKey), claves!().map(hashKey)];
    expect(una).toEqual(otra);
    expect(new Set(una).size).toBe(una.length);
  });

  it("«Contra mí» distingue la ficha agrupada de la de una sola identidad", () => {
    const { contraMi } = k.competitiveKeys;
    expect(contraMi("42", 21, 24, "42,43")).not.toEqual(contraMi("42", 21, 24));
  });

  it("el hilo de comentarios normaliza el id a texto", () => {
    // La página pasa el número y el hilo la cadena: sin normalizar serían dos entradas.
    expect(k.pursuitCommentKeys.thread(7)).toEqual(k.pursuitCommentKeys.thread("7"));
  });

  it("la ventana de Dirección entra en la clave: «12 meses» y «Este año» son dos respuestas", () => {
    const { direccion } = k.pursuitKeys;
    expect(direccion(21, "2025-10-09T00:00:00.000Z")).not.toEqual(direccion(21, "2026-01-01T00:00:00.000Z"));
    // Sin ventana es la misma clave que con los dos extremos a `null`.
    expect(direccion(21)).toEqual(direccion(21, null, null));
  });
});

describe("`all` invalida de verdad a sus hijas", () => {
  it("invalidar `pursuits` marca lista, detalle, métricas y agenda, y no el hilo de comentarios", () => {
    const claves = [
      k.pursuitKeys.list({ estado: "abierto" }),
      k.pursuitKeys.detail("7"),
      k.pursuitKeys.metrics,
      k.pursuitKeys.agenda,
    ];
    // `pursuit-comments` tiene su propia raíz: `use-pursuit-comments.ts` invalida las dos.
    const client = cacheCon([...claves, k.pursuitCommentKeys.thread(7)]);

    void client.invalidateQueries({ queryKey: k.pursuitKeys.all });

    const invalidadas = client.getQueryCache().findAll({ predicate: (query) => query.state.isInvalidated });
    expect(invalidadas.map((query) => query.queryKey)).toEqual(claves);
  });

  it("lo que invalida la puntuación del Radar alcanza la de las filas de Licitaciones y la de la ficha", () => {
    // Guardar el perfil o los pesos invalida `radarKeys.scoring`.
    const claves = [k.radarKeys.scoringBatch(1, ["ES-1"]), k.radarKeys.enPlazo(1)];
    const client = cacheCon(claves);
    void client.invalidateQueries({ queryKey: k.radarKeys.scoring });
    expect(claves.map((clave) => client.getQueryState(clave)?.isInvalidated)).toEqual([true, true]);
  });

  it("el inventario de claves huérfanas de su `all` no crece por descuido", () => {
    // Conservan su literal histórico y cada sitio de uso las invalida a mano:
    // añadir una aquí es una decisión.
    const cache = cacheCon(TODAS.map(({ clave }) => clave)).getQueryCache();
    const huerfanas = TODAS.filter(
      ({ clave, raiz }) => raiz && !cache.findAll({ queryKey: raiz }).some((q) => q.queryHash === hashKey(clave)),
    );

    expect(huerfanas.map(({ nombre }) => nombre).sort()).toEqual([
      "competitiveKeys.companyAwards",
      "competitiveKeys.companyProfile",
      "empresasKeys.detail",
      "empresasKeys.perfil",
      "empresasKeys.reviews",
      "empresasKeys.stats",
      "feedbackKeys.modelInfo",
      "feedbackKeys.queue",
      "feedbackKeys.stats",
      "fichaKeys.estado",
      "organizationKeys.capabilities",
      "organizationKeys.members",
      "organizationKeys.nifs",
      "organizationKeys.settings",
    ]);
  });
});
