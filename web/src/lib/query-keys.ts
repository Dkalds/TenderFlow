/**
 * Registro único de claves de React Query.
 *
 * # Por qué existe
 *
 * Hasta 2026-09 no había convención: convivían cuatro fábricas locales
 * (`licitacionKeys`, `pursuitKeys`, `pursuitCommentKeys`,
 * `organizationSettingsKeys`) con ~80 literales escritos a mano en el sitio de
 * uso. Una clave literal no la comprueba nadie, así que fallaba en las dos
 * direcciones:
 *
 * - **Dos claves iguales con dos `queryFn` distintas.** `["ask-models"]` estaba
 *   en `hooks/use-ask.ts` (tipada vía `apiGet`, `meta: { silent: true }`) y en
 *   `investigador/page.tsx` (`fetch` crudo, sin tipar). React Query cachea por
 *   clave, no por función: ganaba la que montara primero, así que el contenido
 *   del selector de modelos dependía de en qué orden se abriera la pantalla.
 * - **Dos claves distintas para el mismo dato.** `/analytics/quality` se pedía
 *   con `["analytics-quality"]`, `["analytics-quality-admin"]`,
 *   `["analytics-quality-obs"]` y `["analytics","quality"]`: cuatro entradas de
 *   caché y cuatro peticiones para una respuesta idéntica.
 *
 * # Convención
 *
 * Una fábrica por recurso, con el nombre del recurso como primer segmento y
 * `as const` en todo el retorno (React Query compara por estructura; el
 * `readonly` evita que alguien mute la clave que ya está en la caché).
 *
 *     export const algoKeys = {
 *       all: ["algo"] as const,                       // raíz: invalida el recurso entero
 *       lista: (f: Filtros) => ["algo", "lista", f] as const,
 *       detalle: (id: string) => ["algo", "detalle", id] as const,
 *     };
 *
 * La raíz `all` es lo que hace que `invalidateQueries({ queryKey: algoKeys.all })`
 * alcance a listas y detalles a la vez: React Query hace *prefix matching*.
 *
 * # Regla
 *
 * Una `queryKey` nueva se declara **aquí**, no en el sitio de uso. Si un dato
 * se pide desde dos ficheros, el que se comparte es el hook, no solo la clave:
 * dos `queryFn` distintas bajo la misma clave es el bug de arriba.
 */

import { PURSUITS_AGENDA, PURSUITS_RAIZ } from "./claves-raiz";

/**
 * Organización de una clave con ámbito, tal y como la devuelve
 * `useActiveOrganizationId`: `number` cuando se sabe cuál, `null` cuando no hay
 * ninguna y la resuelve el backend, y `undefined` mientras todavía no se sabe
 * —la consulta está retenida, pero React Query construye igualmente su clave.
 *
 * Se declara aquí en vez de importarse de `hooks/use-organization` porque ese
 * módulo ya importa de éste (`organizationKeys`) y el ciclo no compraría nada:
 * la caché no distingue los dos últimos estados. React Query hashea la clave
 * con `JSON.stringify`, que convierte el `undefined` de un array en `null`, así
 * que «no se sabe» y «no hay ninguna» caen en la misma entrada. No es un
 * problema: la consulta retenida no escribe en ella, y cuando se resuelve a
 * `null` es exactamente la entrada que le toca.
 */
type OrganizacionDeClave = number | null | undefined;

// ---------------------------------------------------------------------------
// Sesión y metadatos
// ---------------------------------------------------------------------------

// `authKeys` vive en `claves-raiz.ts` (lo importa `lib/auth.tsx`, que va en
// todas las rutas) y se reexporta aquí para que el registro siga completo.
export { authKeys } from "./claves-raiz";

export const metaKeys = {
  all: ["meta"] as const,
  /** Catálogos de filtros (`GET /meta/filters`). */
  filters: ["meta", "filters"] as const,
  lastExtraction: ["meta", "last-extraction"] as const,
};

// ---------------------------------------------------------------------------
// Licitaciones y su ficha
// ---------------------------------------------------------------------------

export const licitacionKeys = {
  all: ["licitacion"] as const,
  detail: (id: string) => ["licitacion", id] as const,
  /** `GET /licitaciones/{id}/similares`, con el tope de parecidos que se pide. */
  similares: (id: string, limite: number) => ["licitacion", id, "similares", limite] as const,
  /** `GET /licitaciones/{id}/checklist`: el «¿cumplo?» antes de abrir la oportunidad. */
  checklist: (id: string) => ["licitacion", id, "checklist"] as const,
  /** `GET /licitaciones/{id}/historial-propio`. */
  historialPropio: (id: string) => ["licitacion", id, "historial-propio"] as const,
  /** `GET /licitaciones/{id}/marco`. */
  marco: (id: string) => ["licitacion", id, "marco"] as const,
  /** `GET /licitaciones/{id}/licitadores`. */
  licitadores: (id: string) => ["licitacion", id, "licitadores"] as const,
};

export const licitacionesKeys = {
  all: ["licitaciones"] as const,
  list: (params: Record<string, string>) => ["licitaciones", params] as const,
  /** Las que cierran en una ventana, para el Resumen (`GET /licitaciones/cursor`). */
  cierres: (params: Record<string, string>) => ["licitaciones", "cierres", params] as const,
  /** Cuáles de unas licitaciones dadas cumplen los filtros (la misma ruta, con `ids`). */
  enAmbito: (consulta: string) => ["licitaciones", "en-ambito", consulta] as const,
  /** Todo lo que ya no está en plazo (`GET /licitaciones/fuera-de-plazo`). Sin Score: es lo mismo para todos. */
  fueraDePlazo: ["licitaciones", "fuera-de-plazo"] as const,
};

export const documentosKeys = {
  all: ["documentos"] as const,
  /** Compartida por `DocumentosBlock` y la ficha: una sola petición. */
  byLicitacion: (licitacionId: string) => ["documentos", licitacionId] as const,
  /** Qué cambió entre versiones (`GET /licitaciones/{id}/cambios-pliego`). */
  cambios: (licitacionId: string) => ["documentos", licitacionId, "cambios"] as const,
};

/**
 * Biblioteca de documentos de la organización (`GET /organizations/{id}/documentos`,
 * CU-45). La leen Equipo, los adjuntos de una oportunidad y su kit.
 */
export const bibliotecaKeys = {
  all: ["biblioteca"] as const,
  lista: (organizationId: number | null | undefined) => ["biblioteca", organizationId] as const,
};

export const eventosKeys = {
  all: ["eventos"] as const,
  byLicitacion: (licitacionId: string) => ["eventos", licitacionId] as const,
};

export const tecnologiasKeys = {
  all: ["tecnologias"] as const,
  byLicitacion: (licitacionId: string) => ["tecnologias", licitacionId] as const,
};

export const prediccionKeys = {
  baja: (licitacionId: string) => ["prediccion-baja", licitacionId] as const,
  calibracion: ["calibracion-baja"] as const,
  escenarios: (licitacionId: string | null) => ["price-scenarios", licitacionId] as const,
};

export const fichaKeys = {
  all: ["tender-fact-sheet"] as const,
  detail: (licitacionId: string) => ["tender-fact-sheet", licitacionId] as const,
  estado: (licitacionId: string) => ["tender-fact-sheet-estado", licitacionId] as const,
};

/**
 * Herramientas que leen la ficha del pliego (F2.2, F2.5, F2.6, F2.8).
 *
 * Raíces propias y no bajo `tender-fact-sheet`: el `setQueryData` de la
 * extracción escribe en `fichaKeys.detail`, y una clave hija con otra forma
 * de dato compartiría prefijo con ella sin compartir tipo.
 */
export const simuladorKeys = {
  all: ["simulador-precio"] as const,
  detail: (
    licitacionId: string,
    lote: string | null,
    bajas: readonly number[] = [],
    referencia: number | null = null,
    media: number | null = null,
  ) => ["simulador-precio", licitacionId, lote, [...bajas], referencia, media] as const,
};

export const paginaKeys = {
  all: ["pagina-pliego"] as const,
  detail: (licitacionId: string, documentoId: number, pagina: number, inicio: number | null, fin: number | null) =>
    ["pagina-pliego", licitacionId, documentoId, pagina, inicio, fin] as const,
};

export const guionKeys = {
  all: ["guion-oferta"] as const,
  detail: (licitacionId: string) => ["guion-oferta", licitacionId] as const,
};

export const comparacionKeys = {
  all: ["comparar-fichas"] as const,
  /** El orden importa: es el de las columnas que eligió el usuario. */
  fichas: (ids: readonly string[]) => ["comparar-fichas", [...ids]] as const,
};

// ---------------------------------------------------------------------------
// Analítica
// ---------------------------------------------------------------------------

export const analyticsKeys = {
  all: ["analytics"] as const,
  /**
   * Una sola clave para `GET /analytics/quality`.
   *
   * Tenía cuatro (`analytics-quality`, `-admin`, `-obs`, `["analytics","quality"]`)
   * para una respuesta idéntica: cuatro entradas de caché y cuatro peticiones.
   */
  quality: ["analytics", "quality"] as const,
  sourceFreshness: ["analytics", "source-freshness"] as const,
  /**
   * Recuento de la barra de ámbito (`useRecuentoAmbito`), que comparte con
   * Mercado › Órganos. Lleva nombre propio porque la barra vive en el layout y
   * crea su consulta antes que el `HydrationBoundary` de la página, que entonces
   * solo hidrata esa clave en un efecto (TanStack): una pantalla que pidiera el
   * overview en servidor necesita otra, `["analytics", "overview"]`, o su HTML
   * saldría sin él. Con el mismo prefijo, invalidar esa alcanza a las dos.
   */
  overview: (params: Record<string, string>) =>
    ["analytics", "overview", "recuento-ambito", "/api/v1/analytics/overview", params] as const,
  /**
   * Diff personal de Mi Watchlist (`GET /analytics/resumen/desde-mi-ultima-visita`,
   * F5.4). No se comparte con `resumen/novedades`: es otra pregunta y otro
   * endpoint.
   */
  desdeUltimaVisita: (organizationId: OrganizacionDeClave) =>
    ["analytics", "resumen", "desde-mi-ultima-visita", organizationId] as const,
  /** Prefijo de `desdeUltimaVisita`: lo invalida «Marcar todo como visto» en cualquier organización. */
  desdeUltimaVisitaTodas: ["analytics", "resumen", "desde-mi-ultima-visita"] as const,
  /**
   * **Prefijo** de las licitaciones nuevas desde la última visita
   * (`GET /analytics/resumen/novedades`). La consulta va con el ámbito
   * (`resumen/_hooks/use-novedades.ts`, vía `useFilteredQuery`), así que su
   * clave completa lleva detrás la URL y los filtros; esto es lo que se
   * invalida. Comparte la marca con `desdeUltimaVisita`, y «Marcar todo como
   * visto» invalida las dos.
   */
  novedades: ["analytics", "resumen", "novedades"] as const,
};

export const radarKeys = {
  all: ["radar"] as const,
  scoring: ["radar", "scoring"] as const,
  /**
   * Score de unas licitaciones sueltas (las filas de `detalle`, una ficha). Se
   * calcula con el perfil de la organización: sin ella en la clave, cambiar de
   * organización servía el de la anterior desde la caché. Cuelga de `scoring`,
   * que es lo que invalida guardar el perfil o los pesos.
   */
  scoringBatch: (organizationId: OrganizacionDeClave, ids: readonly string[], tecnologia?: string) =>
    ["radar", "scoring", organizationId, "batch", ids, tecnologia ?? null] as const,
  /**
   * Todo lo que se puede licitar hoy (`GET /licitaciones/en-plazo`): trae el Score, y por
   * eso cuelga de `scoring`. Con `consulta`, los ids de las que casan con un texto o una etiqueta.
   */
  enPlazo: (organizationId: OrganizacionDeClave, consulta = "") =>
    ["radar", "scoring", organizationId, "en-plazo", consulta] as const,
  scopedScoring: (
    organizationId: OrganizacionDeClave,
    tecnologia: string | null,
    soloElegibles = false,
    deMisAlertas = false,
    conOportunidad = false,
    paraTi = false,
  ) =>
    [
      "radar",
      "scoring",
      organizationId,
      tecnologia,
      ...(soloElegibles ? ["elegibles"] : []),
      ...(deMisAlertas ? ["alertas"] : []),
      ...(paraTi ? ["para-ti"] : []),
      ...(conOportunidad ? ["con-oportunidad"] : []),
    ] as const,
  // Cuelga de `scoring`: lo que invalida el ranking (pesos, una oportunidad que cambia de fase) la alcanza.
  porIds: (
    segmento: "dismissed-tenders" | "followed-tenders",
    organizationId: OrganizacionDeClave,
    visibles: readonly string[],
    tecnologia: string | null = null,
  ) => ["radar", "scoring", organizationId, segmento, visibles, tecnologia] as const,
  // También de `scoring`: guardar el perfil o el NIF cambia qué contratos entran.
  subcontratas: (organizationId: OrganizacionDeClave, limite: number) =>
    ["radar", "scoring", organizationId, "subcontratas", limite] as const,
  dismissals: ["radar", "dismissals"] as const,
  descartes: (organizationId: OrganizacionDeClave) => ["radar", "dismissals", organizationId] as const,
  proximas: (limite: number) => ["radar", "proximas", limite] as const,
};

// ---------------------------------------------------------------------------
// Asistente / investigador
// ---------------------------------------------------------------------------

export const askKeys = {
  /**
   * Catálogo de modelos LLM. Una sola clave **y una sola `queryFn`**: la
   * tipada de `hooks/use-ask.ts`. La copia sin tipar de `investigador` se
   * retiró — ver la cabecera de este fichero.
   */
  models: ["ask-models"] as const,
};

export const investigadorKeys = {
  all: ["investigador"] as const,
  /**
   * Una búsqueda del Investigador. La petición entera entra en la clave: la
   * misma frase con otro ámbito, otro número de resultados o sin interpretar
   * es otra respuesta. Es lo que hace que volver de una ficha encuentre la
   * lista donde estaba, sin pedirla otra vez.
   */
  busqueda: (peticion: Readonly<Record<string, unknown>>) => ["investigador", "busqueda", peticion] as const,
  /** Si la cuenta tiene encendidas las preguntas. */
  preguntasActivas: ["investigador", "preguntas-activas"] as const,
  /** La respuesta a una frase o a una ficha corregida, con la petición entera. */
  pregunta: (peticion: object | null) => ["investigador", "pregunta", peticion] as const,
  /** Lo que se dibuja de esa respuesta: no cambia al ordenarla ni al pedir más. */
  criba: (peticion: object | null) => ["investigador", "criba", peticion] as const,
  /** Cuántas licitaciones hay de cada tecnología, sin el ámbito de la barra. */
  tecnologias: ["investigador", "tecnologias"] as const,
  /** Las consultas recientes de la cuenta (`/me/consultas-recientes`). */
  historial: ["investigador", "historial"] as const,
};

// ---------------------------------------------------------------------------
// Watchlist y reglas
// ---------------------------------------------------------------------------

export const watchlistKeys = {
  items: ["watchlist-items"] as const,
  /** Prefijo de los listados de reglas: invalidarlo los refresca en cualquier organización. */
  rules: ["watchlist-rules"] as const,
  /** Las reglas de la organización activa (`GET /watchlist/rules?organization_id=`). */
  reglasDe: (organizationId: OrganizacionDeClave) => ["watchlist-rules", organizationId] as const,
  /** Prefijo de los resultados combinados: editar una regla no cambia sus ids, pero sí lo que casa. */
  combinados: ["watchlist-combined"] as const,
  combined: (organizationId: OrganizacionDeClave, ruleIds: string) =>
    ["watchlist-combined", organizationId, ruleIds] as const,
  /** Lo que se entiende de una frase y lo que traería hoy, sin guardar nada. */
  previaDeFrase: (organizationId: OrganizacionDeClave, frase: string) =>
    ["watchlist-previa", organizationId, frase] as const,
  /** Contratos de tus reglas que vencen: cuelga de las reglas, y se refresca con ellas. */
  vencimientos: (organizationId: OrganizacionDeClave) => ["watchlist-rules", organizationId, "vencimientos"] as const,
  /** Empresas seguidas (`GET /competitive/watchlist`). */
  empresas: ["watchlist-empresas"] as const,
};

/**
 * Seguimiento unificado (`GET /follows`, ADR-031): clave por `(tipo, signo)`
 * para que seguir un recurso no invalide listas de otro tipo.
 */
export const followKeys = {
  all: ["follows"] as const,
  lista: (tipo: string, kind = "seguir") => ["follows", tipo, kind] as const,
};

// ---------------------------------------------------------------------------
// Campana (avisos de la organización activa)
// ---------------------------------------------------------------------------

/**
 * La bandeja de la campana (`hooks/use-avisos.ts`). La raíz es `notifications`
 * a propósito: `providers.tsx` vuelve a pedir ese prefijo al volver a la
 * pestaña, porque el número del distintivo es lo primero que se mira.
 */
export const avisosKeys = {
  all: ["notifications"] as const,
  /** Prefijo de todas las páginas: lo que marcar como leído reescribe e invalida. */
  alertas: ["notifications", "alertas"] as const,
  pagina: (organizationId: OrganizacionDeClave, estado: string, limit: number, offset: number) =>
    ["notifications", "alertas", organizationId ?? null, estado, limit, offset] as const,
};

// ---------------------------------------------------------------------------
// Empresas y competencia
// ---------------------------------------------------------------------------

export const empresasKeys = {
  all: ["empresas"] as const,
  /**
   * Una página concreta del maestro. Lleva dentro los cuatro parámetros que la
   * definen —búsqueda, página, columna y sentido— porque el orden y la
   * paginación los resuelve el servidor: con la clave anterior (sólo la
   * búsqueda) pasar de página o cambiar de columna devolvía la página
   * cacheada, y la tabla se quedaba quieta como si el clic no existiera.
   */
  list: (search: string, page = 0, sort = "importe", order = "desc") =>
    ["empresas", search, page, sort, order] as const,
  stats: ["empresas-stats"] as const,
  reviews: ["empresa-reviews"] as const,
  detail: (empresaId: number | string) => ["empresa-detail", empresaId] as const,
  perfil: (empresaId: number | string) => ["empresa-perfil", empresaId] as const,
};

export const competitiveKeys = {
  all: ["competitive"] as const,
  companyProfile: (empresaId: number | string, scopeQuery: string) =>
    ["competitive-company-profile", empresaId, scopeQuery] as const,
  companyAwards: (empresaId: number | string, params: string | Record<string, string>) =>
    ["competitive-company-awards", empresaId, params] as const,
  /**
   * Cruces con un competidor (`GET /competitive/empresas/{key}/contra-mi`,
   * F3.2). Lleva la organización: son las oportunidades de ese equipo. Y el
   * grupo que se manda en `empresa_ids`, o `null` sin él: la ficha de una
   * identidad y la del grupo que la contiene son respuestas distintas.
   */
  contraMi: (empresaKey: string, organizationId: OrganizacionDeClave, meses: number, grupo: string | null = null) =>
    ["competitive", "contra-mi", empresaKey, organizationId, meses, grupo] as const,
  /** Socios de UTE de un segmento (`GET /competitive/partners`, F3.3). */
  partners: (cpv: string | null, ccaa: string | null, limite: number) =>
    ["competitive", "partners", cpv, ccaa, limite] as const,
  /**
   * Competencia esperada de un expediente
   * (`GET /licitaciones/{id}/competencia-esperada`). Lleva la organización: la
   * respuesta saca de los rivales a la que mira y declara su cuota aparte.
   */
  competenciaEsperada: (licitacionId: string, organizationId: OrganizacionDeClave) =>
    ["competitive", "competencia-esperada", licitacionId, organizationId] as const,
  /**
   * Movimientos de las empresas vigiladas en los últimos `dias`
   * (`GET /competitive/watchlist/movimientos`). Bajo la raíz `competitive`:
   * invalidarla los refresca con el resto de la competencia.
   */
  watchlistMovimientos: (dias: number) => ["competitive", "watchlist-movimientos", dias] as const,
};

// ---------------------------------------------------------------------------
// Búsqueda global (paleta ⌘K)
// ---------------------------------------------------------------------------

export const searchKeys = {
  all: ["search"] as const,
  /** `GET /search/global` (F1.2), por término y organización activa. */
  global: (q: string, organizationId: OrganizacionDeClave) => ["search", "global", q, organizationId] as const,
};

// ---------------------------------------------------------------------------
// Pipeline (pursuits) y organizaciones
// ---------------------------------------------------------------------------

export const pursuitKeys = {
  all: PURSUITS_RAIZ,
  /** `mutationKey` del alta: el Radar mira con ella qué expediente se está abriendo. */
  crear: ["pursuits", "crear"] as const,
  /** Prefijo de todos los listados/tableros de oportunidades (`pursuitKeys.list`). */
  lists: ["pursuits", "list"] as const,
  list: (filters: object) => ["pursuits", "list", filters] as const,
  /** Prefijo de `licitaciones`: invalida el índice de expedientes con oportunidad. */
  licitacionesTodas: ["pursuits", "licitaciones"] as const,
  /** Todos los `licitacion_id` con oportunidad (`useLicitacionesConPursuit`, todas las páginas). */
  licitaciones: (organizationId: OrganizacionDeClave) => ["pursuits", "licitaciones", organizationId] as const,
  detail: (id: string) => ["pursuits", "detail", id] as const,
  metrics: ["pursuits", "metrics"] as const,
  /** Prefijo de `pulso`: lo cambia cualquier escritura en una oferta, sus tareas o su hilo. */
  pulsoTodos: ["pursuits", "pulso"] as const,
  /** Lo que se mueve en cada oferta abierta y quién la lleva (`GET /pursuits/pulso`). */
  pulso: (organizationId: OrganizacionDeClave) => ["pursuits", "pulso", organizationId] as const,
  /**
   * Las mismas métricas con el periodo que elige Oportunidades → Resultados
   * (`period_from`/`period_to` de `GET /pursuits/metrics`).
   *
   * Sin periodo devuelve **exactamente** la clave de `usePursuitMetrics`
   * (`[...metrics, organizationId]`), porque sin periodo es la misma petición:
   * así las pestañas, «En juego» y «Resultados» comparten una entrada de
   * caché en vez de pedir dos veces lo mismo. Con periodo, dos segmentos más y
   * una entrada por ventana; `pursuits` sigue siendo prefijo de todas, que es
   * lo que hace que cerrar una oportunidad las invalide.
   */
  metricsPeriodo: (organizationId: OrganizacionDeClave, desde: string | null, hasta: string | null) =>
    desde == null && hasta == null
      ? (["pursuits", "metrics", organizationId] as const)
      : (["pursuits", "metrics", organizationId, desde, hasta] as const),
  agenda: PURSUITS_AGENDA,
  /**
   * Contraste ficha × capacidad de una oportunidad
   * (`GET /pursuits/{id}/checklist`, S2.3).
   */
  checklist: (pursuitId: number | string) => ["pursuits", "checklist", String(pursuitId)] as const,
  /**
   * Prefijos del contraste y del kit de todas las oportunidades. Los dos salen
   * de la ficha del pliego, que es de la licitación y no de la oportunidad:
   * al terminar una extracción se invalidan sin saber qué oportunidad la mira.
   */
  checklistTodos: ["pursuits", "checklist"] as const,
  kitTodos: ["pursuits", "kit"] as const,
  /**
   * Prefijo de todas las puntuaciones go/no-go. Cambiar los pesos de la
   * organización (Equipo → Organización) recalcula el total y la recomendación
   * de **todas** las oportunidades: la mutación de pesos invalida este prefijo
   * sin saber cuáles hay abiertas.
   */
  goNoGoTodas: ["pursuits", "go-no-go"] as const,
  /**
   * Matriz go/no-go de una oportunidad (`GET /pursuits/{id}/go-no-go`, C6.4).
   * Cuelga de la raíz `pursuits`: tomar la decisión cambia `discrepa`, y las
   * mutaciones de pursuits ya invalidan por ese prefijo.
   */
  goNoGo: (pursuitId: number | string) => ["pursuits", "go-no-go", String(pursuitId)] as const,
  /**
   * Tareas de una oportunidad (`GET /pursuits/{id}/tasks`, C6.1). Cuelga de la
   * raíz `pursuits` a propósito: crear o completar una tarea recalcula
   * `next_action` en servidor, así que la agenda y la ficha tienen que volver
   * a pedirse — y la invalidación por prefijo que ya hacen las mutaciones de
   * pursuits las alcanza sin enumerarlas.
   */
  tasks: (pursuitId: number | string) => ["pursuits", "tasks", String(pursuitId)] as const,
  /** Enlaces compartibles revocables de comité (CU-40). */
  enlacesCompartidos: (pursuitId: number | string) => ["pursuits", "enlaces-compartidos", String(pursuitId)] as const,
  /**
   * Adjuntos propios de una oportunidad (`GET /pursuits/{id}/adjuntos`, C6.3).
   * Cuelga de la raíz `pursuits` como las tareas: son trabajo de la oportunidad.
   */
  adjuntos: (pursuitId: number | string) => ["pursuits", "adjuntos", String(pursuitId)] as const,
  /** Coste y margen de la oferta (`GET /pursuits/{id}/costes`, CU-44): cambia con el precio. */
  costes: (pursuitId: number | string) => ["pursuits", "costes", String(pursuitId)] as const,
  /** Qué les falta a los documentos del kit (`GET /pursuits/{id}/kit/documentos/{plantilla}`, CU-46). */
  documentosKit: (pursuitId: number | string) => ["pursuits", "documentos-kit", String(pursuitId)] as const,
  /** Prefijo de `miBaja` para invalidar sin acoplarse a una sola organización. */
  miBajaTodas: ["pursuits", "mi-baja"] as const,
  /**
   * «Mi baja frente al mercado» de la organización (`GET /pursuits/mi-baja`,
   * C6.5). Bajo la raíz `pursuits`: fijar una oferta presentada cambia la
   * media.
   */
  miBaja: (organizationId: OrganizacionDeClave) => ["pursuits", "mi-baja", organizationId] as const,
  /**
   * Política de adjuntos del entorno (`GET /pursuits/adjuntos/politica`): si hay
   * almacén, el tope y los tipos. No depende de la organización.
   */
  adjuntosPolitica: ["pursuits", "adjuntos-politica"] as const,
  /**
   * Propuesta de pesos a partir de los cierres con desglose sellado
   * (`GET /pursuits/weights-proposal`, S3.3). Cuelga de la raíz `pursuits`
   * a propósito: cerrar una oportunidad cambia su base.
   */
  weightsProposal: ["pursuits", "weights-proposal"] as const,
  /** Prefijo de `direccion` para invalidar cualquier ventana de fechas. */
  direccionTodos: ["pursuits", "direccion"] as const,
  /**
   * Cuadro de mando de Dirección (`GET /pursuits/direccion`, F4.2), por
   * organización y ventana de cierres. Lleva la organización porque sin ella
   * el backend resuelve la personal, que no tiene las oportunidades del
   * equipo, y la ventana porque cada una es una respuesta distinta. Cuelga de
   * `pursuits` por lo mismo que `weightsProposal`: cerrar una oportunidad
   * cambia el win rate.
   */
  direccion: (organizationId: OrganizacionDeClave, desde: string | null = null, hasta: string | null = null) =>
    ["pursuits", "direccion", organizationId, desde, hasta] as const,
  /** Prefijo de `direccionCarga`. */
  direccionCargaTodas: ["pursuits", "direccion-carga"] as const,
  /**
   * Carga del equipo (`GET /pursuits/direccion/carga`): quién tiene qué
   * abierto. Cuelga de `pursuits`: asignar, mover o cerrar una oportunidad
   * cambia la carga de alguien.
   */
  direccionCarga: (organizationId: OrganizacionDeClave) => ["pursuits", "direccion-carga", organizationId] as const,
  /** Prefijo de `actividad` para invalidar cualquier filtro de usuario. */
  actividadTodas: ["pursuits", "actividad"] as const,
  /**
   * Feed de actividad del equipo (`GET /pursuits/actividad`, F4.5), por
   * organización y persona filtrada. Cuelga de `pursuits`: cada mutación de una
   * oportunidad escribe en el ledger que este feed lee.
   */
  actividad: (organizationId: OrganizacionDeClave, usuario: number | null) =>
    ["pursuits", "actividad", organizationId, usuario] as const,
  /** Prefijo de `kit` para una oportunidad concreta, sin acoplarse a la organización. */
  kits: (pursuitId: string | number) => ["pursuits", "kit", String(pursuitId)] as const,
  /**
   * Kit de presentación de una oportunidad (`GET /pursuits/{id}/kit`, F2.3).
   * Cuelga de `pursuits`: asignar un documento crea una tarea y cambia la
   * próxima acción de la oportunidad, que leen el tablero y la agenda.
   */
  kit: (pursuitId: number | string, organizationId: OrganizacionDeClave) =>
    ["pursuits", "kit", String(pursuitId), organizationId] as const,
  controlOferta: (pursuitId: number | string, organizationId: OrganizacionDeClave) =>
    ["pursuits", "detail", String(pursuitId), "control", organizationId] as const,
  /** Prefijo de `preguntas`: las propuestas y el plazo salen de la ficha del pliego. */
  preguntasTodas: ["pursuits", "preguntas"] as const,
  /** Preguntas al órgano de una oportunidad (`GET /pursuits/{id}/preguntas`, CU-48). */
  preguntas: (pursuitId: number | string, organizationId: OrganizacionDeClave) =>
    ["pursuits", "preguntas", String(pursuitId), organizationId] as const,
  /** Prefijo de cartera, su resumen y su cronología de eventos. */
  carteraTodas: ["pursuits", "cartera"] as const,
  /** Contratos ganados en ejecución (`GET /pursuits/cartera`, F4.3). */
  cartera: (organizationId: OrganizacionDeClave) => ["pursuits", "cartera", organizationId] as const,
  /**
   * Agregados de la cartera (`GET /pursuits/cartera/resumen`). Clave hermana y
   * no hija de `cartera(...)`: son dos respuestas distintas de la misma
   * pantalla y ninguna se deriva de la otra. Lo que invalidan las mutaciones es
   * `pursuits`, que es prefijo de las dos.
   */
  carteraResumen: (organizationId: OrganizacionDeClave) => ["pursuits", "cartera", "resumen", organizationId] as const,
  /**
   * Cronología del contrato de una entrada de cartera
   * (`GET /pursuits/cartera/{id}/eventos`). Va por contrato porque es el
   * detalle del inspector: se pide el del seleccionado, no el de la tabla.
   */
  carteraEventos: (carteraId: number | string, organizationId: OrganizacionDeClave) =>
    ["pursuits", "cartera", "eventos", String(carteraId), organizationId] as const,
  /** Obligaciones de un contrato (`GET /pursuits/cartera/{id}/obligaciones`). */
  carteraObligaciones: (carteraId: number | string, organizationId: OrganizacionDeClave) =>
    ["pursuits", "cartera", "obligaciones", String(carteraId), organizationId] as const,
};

/**
 * Cuentas objetivo de la organización (F1.5): los órganos que sigue. `all` es
 * prefijo de todas, así que seguir o dejar de seguir desde cualquier pantalla
 * refresca la lista, el resumen y la ficha.
 *
 * `buscarOrganos` lleva el término: cada tecla es otra respuesta, y con la
 * misma clave el buscador enseñaría los candidatos del término anterior.
 */
export const cuentaKeys = {
  all: ["cuentas"] as const,
  lista: (organizationId: OrganizacionDeClave) => ["cuentas", "lista", organizationId] as const,
  resumen: (organizationId: OrganizacionDeClave) => ["cuentas", "resumen", organizationId] as const,
  /** La ficha de `/organos/ficha`: lleva la cuenta dentro, y por eso cambia con ellas. */
  fichaOrgano: (organizationId: OrganizacionDeClave, cual: { organo: string } | { cuentaId: number }) =>
    ["cuentas", "ficha-organo", organizationId, cual] as const,
  buscarOrganos: (organizationId: OrganizacionDeClave, termino: string) =>
    ["cuentas", "buscar-organos", organizationId, termino] as const,
};

/**
 * Todos los órganos, se sigan o no. `lista` y `reparto` son prefijos de
 * `filteredQueryKey`, que añade URL y ámbito; `contratacion` no lleva ámbito.
 */
export const organoKeys = {
  lista: ["organos", "lista"] as const,
  reparto: ["organos", "reparto"] as const,
  contratacion: (organo: string) => ["organos", "contratacion", organo] as const,
};

/**
 * Etiquetas de organización (F1.6). `porObjeto` lleva los ids pedidos porque
 * la respuesta sólo trae los objetos de esa página; `all` es prefijo de todo y
 * es lo que invalidan las mutaciones.
 */
export const etiquetaKeys = {
  all: ["etiquetas"] as const,
  lista: (organizationId: OrganizacionDeClave) => ["etiquetas", "lista", organizationId] as const,
  porObjeto: (organizationId: OrganizacionDeClave, objetoTipo: string, ids: readonly string[]) =>
    ["etiquetas", "por-objeto", organizationId, objetoTipo, [...ids].sort()] as const,
};

export const pursuitCommentKeys = {
  all: ["pursuit-comments"] as const,
  thread: (pursuitId: number | string) => ["pursuit-comments", String(pursuitId)] as const,
};

// `organizationKeys` vive en `claves-raiz.ts`: lo importa `hooks/use-organization`,
// que entra hasta en `/login`. Se reexporta para que el registro siga completo.
export { organizationKeys } from "./claves-raiz";

export const perfilKeys = {
  /** Perfil de scoring del usuario (`GET /me/profile`). */
  me: ["me", "profile"] as const,
  /**
   * Prefijo de lo que se calcula con el perfil. Cuelga de `me` a propósito: la
   * vista previa compara contra el perfil guardado, así que guardar, borrar o
   * aplicar una propuesta la dejan vieja aunque el cuerpo no cambie —el «sube 6»
   * de antes de guardar ya no es verdad después—.
   */
  calculado: ["me", "profile", "calculado"] as const,
  /** Lo que sale con un perfil sin guardar (`POST /me/profile/preview`). */
  preview: (organizationId: OrganizacionDeClave, cuerpo: string) =>
    ["me", "profile", "calculado", "preview", organizationId, cuerpo] as const,
  /** Por qué una licitación es para ti, o no, con ese perfil (`POST /me/profile/encaje`). */
  encaje: (cuerpo: string, licitacionId: string | null) =>
    ["me", "profile", "calculado", "encaje", cuerpo, licitacionId] as const,
  /** Las dos últimas semanas de avisos con el perfil guardado (`GET /me/notification-preferences/repaso`). */
  repaso: (organizationId: OrganizacionDeClave) => ["me", "profile", "calculado", "repaso", organizationId] as const,
  /** Prefijo del repaso: cambia también al tocar los ajustes de avisos. */
  repasos: ["me", "profile", "calculado", "repaso"] as const,
  /** Perfil propuesto desde los contratos de una empresa (`GET /me/profile/propuesta`). */
  propuesta: (empresaId: number) => ["propuesta-de-perfil", empresaId] as const,
  /** La misma, pedida con su NIF: `null` si no la conocemos. */
  propuestaPorNif: (nif: string) => ["propuesta-de-perfil", "nif", nif] as const,
  /** Empresas por nombre o NIF, para elegir la tuya. */
  empresas: (texto: string) => ["propuesta-de-perfil", "empresas", texto] as const,
};

export const calendarioKeys = {
  enlace: ["calendario", "enlace"] as const,
};

// ---------------------------------------------------------------------------
// Operación (Ops)
// ---------------------------------------------------------------------------

export const feedbackKeys = {
  all: ["feedback"] as const,
  /** Compartida por la tira de salud de Ops y por Active Learning. */
  stats: ["feedback-stats"] as const,
  modelInfo: ["feedback-model-info"] as const,
  queue: (strategy: string) => ["feedback-queue", strategy] as const,
  /** La taxonomía del formulario de revisión (`GET /feedback/taxonomia`). */
  taxonomia: ["feedback", "taxonomia"] as const,
};

export const webhookKeys = {
  all: ["webhooks"] as const,
  deEquipo: (organizationId: number) => ["webhooks", "organizacion", organizationId] as const,
  eventTypes: ["webhooks", "event-types"] as const,
  deliveries: (webhookId: number | null) => ["webhooks", "deliveries", webhookId] as const,
};

export { adminKeys, featureFlagKeys } from "./claves-admin";

export const renovacionesKeys = {
  lista: (meses: number, segmento: Record<string, string>) => ["renovaciones", meses, segmento] as const,
  resumen: (meses: number, segmento: Record<string, string>) => ["renovaciones-resumen", meses, segmento] as const,
};

// ---------------------------------------------------------------------------
// Gobierno de la organización (Equipo)
// ---------------------------------------------------------------------------

/**
 * Cómo decide la organización y qué quedó escrito: los pesos del go/no-go
 * (`GET /organizations/go-no-go/weights`) y su rastro de auditoría
 * (`GET /organizations/{id}/audit`). Comparten raíz porque guardar los pesos
 * escribe en el rastro: invalidar `all` refresca las dos.
 */
export const gobiernoOrgKeys = {
  all: ["gobierno-organizacion"] as const,
  pesosGoNoGo: (organizationId: OrganizacionDeClave) =>
    ["gobierno-organizacion", "pesos-go-no-go", organizationId] as const,
  /** `ensayo`: los pesos y el corte que se prueban, ya en JSON. */
  efectoGoNoGo: (organizationId: OrganizacionDeClave, ensayo: string) =>
    ["gobierno-organizacion", "efecto-go-no-go", organizationId, ensayo] as const,
  auditoria: (organizationId: OrganizacionDeClave, desde: string | null, hasta: string | null) =>
    ["gobierno-organizacion", "auditoria", organizationId, desde, hasta] as const,
};

/** El mercado de los dos últimos años, con todas sus tecnologías (`GET /analytics/mercado`). */
export const mercadoKeys = {
  anual: ["mercado", "anual"] as const,
};

/** Programación del informe semanal por organización (`GET|PUT /organizations/{id}/report-schedule`, T6). */
export const reportScheduleKeys = {
  all: ["report-schedule"] as const,
  detail: (organizationId: OrganizacionDeClave) => ["report-schedule", organizationId] as const,
  vistaPrevia: (organizationId: OrganizacionDeClave) => ["report-schedule", organizationId, "vista-previa"] as const,
};
