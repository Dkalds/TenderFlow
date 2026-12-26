/**
 * Alias con nombre sobre los schemas generados desde OpenAPI.
 *
 * `src/generated/api.d.ts` es 100% generado (`npm run codegen:file`) y solo
 * exporta `paths` / `components` / `operations`. Este módulo NO se genera:
 * da nombres estables a los DTOs que consumen las páginas, de modo que una
 * regeneración del cliente no rompa imports por toda la app.
 *
 * Si el backend renombra un schema, este es el único sitio a tocar.
 */

import type { components, operations } from "@/generated/api";

export type Schemas = components["schemas"];

export type LicitacionSummary = Schemas["LicitacionSummary"];
/**
 * Página de `GET /licitaciones/cursor`, el sucesor del listado por offset
 * (RFC 2026-09-06). `total` sólo llega si se pide `with_total=true`.
 */
export type LicitacionesCursorPage = Schemas["CursorPaginatedResponseWithTotal_LicitacionSummary_"];
export type LicitacionDetail = Schemas["LicitacionDetail"];
/** Quién ganó el expediente o uno de sus lotes, tal como lo publicó la fuente. */
export type Adjudicatario = Schemas["AdjudicatarioOut"];
/** Un lote del expediente (C1.4), tal como lo devuelve la ficha. */
export type Lote = Schemas["LoteOut"];
/** `GET /licitaciones/{id}/similares`: predecesor y parecidos, con método y `n`. */
export type SimilaresResult = Schemas["SimilaresResult"];
export type HistorialPropio = Schemas["HistorialPropio"];
/** `GET /licitaciones/{id}/marco`: admitidos y vigencia de un acuerdo marco o un SDA. */
export type MarcoDeLicitacion = Schemas["MarcoDeLicitacion"];
/** Modificaciones publicadas del contrato, su coste final y lo que amplía su órgano (v180). */
export type ModificacionesDeLicitacion = Schemas["ModificacionesDeLicitacion"];
export type ModificacionPublicada = Schemas["ModificacionPublicada"];
export type CosteDeContrato = Schemas["CosteDeContrato"];
export type NovedadesDeFicha = Schemas["NovedadesDeFicha"];
export type TrendPoint = Schemas["TrendPoint"];
export type TrendsResult = Schemas["TrendsResult"];
export type HistogramBin = Schemas["HistogramBin"];
export type ResumenHoyResult = Schemas["ResumenHoyResult"];
export type ResumenNovedadesResult = Schemas["ResumenNovedadesResult"];
export type TimelineScatterResult = Schemas["TimelineScatterResult"];
export type CalibracionBajaDTO = Schemas["CalibracionBajaDTO"];
export type NotificationsResult = Schemas["NotificationsResult"];
export type AlertItem = Schemas["AlertItem"];
export type EventosFeedResult = Schemas["EventosFeedResult"];

// Renovaciones — primera ola del tipado del contrato (ADR/backlog H2).
// Estas páginas declaraban la forma a mano porque la ruta devolvía
// `dict[str, Any]`; ahora viene del OpenAPI.
export type Renovacion = Schemas["Renovacion"];
export type RenovacionesResult = Schemas["RenovacionesResult"];
export type RenovacionesResumenResult = Schemas["RenovacionesResumenResult"];

// Watchlist — ola de tipado del contrato (backlog «65 operaciones opacas»).
export type WatchlistRuleOut = Schemas["WatchlistRuleOut"];
export type WatchlistRuleMatch = Schemas["WatchlistRuleMatch"];
export type WatchlistFavoriteItem = Schemas["WatchlistFavoriteItem"];

// Cierre del tipado del contrato (2026-08-03): ALLOWED_OPAQUE llegó a 0 —
// las 128 rutas declaran DTO. Aliases de las superficies que las páginas
// consumen con más frecuencia; el resto se importa como Schemas["..."].
// Competencia esperada de la ficha (`GET /licitaciones/{id}/competencia-esperada`):
// cuántos se presentarán, quién lo tiene y contra quién, sobre el segmento del
// propio expediente.
export type CompetenciaEsperada = Schemas["CompetenciaEsperada"];
export type RivalEsperado = Schemas["Rival"];
export type OfertasSegmento = Schemas["OfertasSegmento"];

export type EmpresaDetail = Schemas["EmpresaDetail"];
export type EmpresasStats = Schemas["EmpresasStats"];
export type MetaFilters = Schemas["MetaFilters"];

// Superficies que los hooks declaraban a mano con su propia `interface`. Un
// tipo escrito a mano compila aunque la API nunca envíe ese campo, y el valor
// llega a pantalla como `undefined` — ya pasó dos veces (ver el ítem de
// backlog). Derivarlos del esquema hace que `npm run typecheck` delate la
// divergencia en vez de la UI.
export type SourceFreshness = Schemas["SourceFreshness"];
export type SourceFreshnessResult = Schemas["SourceFreshnessResult"];
export type PriceScenariosResult = Schemas["PriceScenariosResult"];
export type PriceScenario = Schemas["PriceScenario"];
export type HistoricalDistribution = Schemas["HistoricalDistribution"];
export type OrganizationSummary = Schemas["OrganizationSummary"];
export type OrganizationMembershipOut = Schemas["OrganizationMembershipOut"];
export type OrganizationMemberInvite = Schemas["OrganizationMemberInvite"];
export type OrganizationMembershipUpsert = Schemas["OrganizationMembershipUpsert"];
export type AskModelInfo = Schemas["AskModelInfo"];
export type TenderFactSheet = Schemas["TenderFactSheet"];
export type TenderFactSheetRecord = Schemas["TenderFactSheetRecord"];
export type EvidenceRef = Schemas["EvidenceRef"];
/** Estado efímero del BackgroundTask de extracción (extract-async + polling). */
export type FactSheetExtractionState = Schemas["FactSheetExtractionState"];
/**
 * Familias de hechos de la ficha de pliego. El backend las tipa por separado
 * (un criterio de adjudicación tiene `weight_pct`, un aval tiene `amount_eur`);
 * aplanarlas en un solo tipo es lo que hacía `use-tender-fact-sheet` a mano.
 */
export type FactItem = Schemas["FactItem"];
export type WeightedCriterion = Schemas["WeightedCriterion"];
export type MonetaryFact = Schemas["MonetaryFact"];
export type TeamRequirement = Schemas["TeamRequirement"];
export type DeadlineFact = Schemas["DeadlineFact"];
export type LotFact = Schemas["LotFact"];
export type CertificationRequirement = Schemas["CertificationRequirement"];
export type ServiceLevelFact = Schemas["ServiceLevelFact"];
/** Lo que devuelve `POST /watchlist/items`: sin los campos enriquecidos del GET. */
export type WatchlistFavoriteCreated = Schemas["WatchlistFavoriteCreated"];
/** Solo la creación devuelve `secret`, y una única vez. */
export type WebhookCreateResponse = Schemas["WebhookCreateResponse"];
export type WebhookDelivery = Schemas["WebhookDelivery"];
export type WebhookPingResult = Schemas["WebhookPingResult"];
export type WebhookOut = Schemas["WebhookOut"];
export type PrediccionBajaResult = Schemas["PrediccionBajaResult"];

// Ola 1 del tipado del cliente OpenAPI (`src/hooks/**`, backlog «migrar al
// cliente tipado»). Los hooks de pursuits y radar importaban
// `components["schemas"][...]` directamente de `@/generated/api`, saltándose
// esta capa: una regeneración que renombre un schema rompía los imports en
// cada hook en vez de en este único fichero.
export type PursuitDetail = Schemas["PursuitDetail"];
export type PursuitListResponse = Schemas["PursuitListResponse"];
export type PursuitMetrics = Schemas["PursuitMetrics"];
export type PursuitCreate = Schemas["PursuitCreate"];
export type PursuitUpdate = Schemas["PursuitUpdate"];
/**
 * Filtro de plazo del tablero (`GET /pursuits?plazo=`, `shared.dto.PursuitPlazo`).
 * Es un `Literal` de query, no un schema: sale de la operación.
 */
export type PursuitPlazo = NonNullable<
  NonNullable<operations["get_pursuits_api_v1_pursuits_get"]["parameters"]["query"]>["plazo"]
>;
// Hilo de comentarios de una oportunidad (v97): el chat del equipo sobre un
// expediente. `can_delete` viene calculado por la API para quien pregunta.
export type PursuitCommentOut = Schemas["PursuitCommentOut"];
export type PursuitCommentCreate = Schemas["PursuitCommentCreate"];
export type PursuitCommentListResponse = Schemas["PursuitCommentListResponse"];
export type PipelineAgendaResponse = Schemas["PipelineAgendaResponse"];
export type PipelineAgendaItem = Schemas["PipelineAgendaItem"];
export type ScoredOpportunity = Schemas["ScoredOpportunity"];
export type ScoringSignalsHealth = Schemas["ScoringSignalsHealth"];
export type ScoringPreview = Schemas["ScoringPreview"];
export type ScoringPreviewItem = Schemas["ScoringPreviewItem"];

// Envoltorios de respuesta que los hooks declaraban como `interface` local
// (`LastExtractionResponse`, `DismissalsResponse`, `{ items: … }` inline).
export type RadarDismissalsResult = Schemas["RadarDismissalsResult"];
export type RadarDismissalBody = Schemas["RadarDismissalBody"];

// Cuerpos de petición de webhooks: el alta y la edición los describía el hook
// a mano, con `event_types` obligatorio donde la API lo tiene opcional.
export type WebhookCreate = Schemas["WebhookCreate"];
export type WebhookUpdate = Schemas["WebhookUpdate"];

// Adjuntos (pliegos) de una licitación. El bloque de documentos declaraba su
// propia `interface Documento` a mano — justo el patrón que este fichero existe
// para evitar: `status` viajaba en la respuesta desde el principio y la UI no
// lo miraba, así que los enlaces caducados se pintaban como los sanos.
export type DocumentoSummary = Schemas["DocumentoSummary"];
export type DocumentosResult = Schemas["DocumentosResult"];

// Calendario de compromisos y configuración de la organización, añadidos con
// las mejoras de producto de 2026-09. El enlace del ICS es una ruta firmada:
// el cliente le antepone su propio origen (ver `calendario-suscripcion.tsx`).
export type CalendarioEnlace = Schemas["CalendarioEnlace"];
export type OrganizationSettings = Schemas["OrganizationSettings"];
export type OrganizationSettingsOut = Schemas["OrganizationSettingsOut"];

// Ajustes (C7.5) — las tres superficies que C2 expuso en el backend y que no
// consumía nadie: sesiones (C2.1), claves con tier (C2.3) y preferencias de
// notificación (C2.7).
export type MyAccount = Schemas["MyAccountOut"];
export type McpClientsResult = Schemas["McpClientsResult"];
export type OrganizationApiKeysResult = Schemas["OrganizationApiKeysResult"];
export type OrganizationApiKeyCreate = Schemas["OrganizationApiKeyCreate"];
export type SessionsResult = Schemas["SessionsResult"];
export type MyApiKeysResult = Schemas["MyApiKeysResult"];
export type CreatedKey = Schemas["CreatedKey"];
export type RotatedKey = Schemas["RotatedKey"];
export type NotificationPreference = Schemas["NotificationPreference"];
export type NotificationPreferencesResult = Schemas["NotificationPreferencesResult"];

// Herramientas del pliego del plan de funcionalidades 2026-09 que llegaron al
// backend sin pantalla: simulador de puntuación (F2.2), visor de página (F2.5),
// guion de la oferta técnica (F2.6), comparador de fichas (F2.8) y reporte de
// un dato incorrecto (F6.2).
export type SimulacionPrecio = Schemas["SimulacionPrecio"];
export type EscenarioPuntos = Schemas["EscenarioPuntos"];
export type PaginaDocumento = Schemas["PaginaDocumento"];
export type GuionOferta = Schemas["GuionOferta"];
/** F4.3 — resultado de «preparar renovación» sobre un contrato en cartera. */
export type RenovacionPreparada = Schemas["RenovacionPreparada"];
export type GuionCriterio = Schemas["GuionCriterio"];
export type PuntoGuion = Schemas["PuntoGuion"];
/** Extracto literal de un documento que la organización permitió citar (ADR-040). */
export type CitaOrganizacion = Schemas["CitaOrganizacion"];
export type ComparacionFichas = Schemas["ComparacionFichas"];
export type FilaComparacion = Schemas["FilaComparacion"];
export type CeldaComparacion = Schemas["CeldaComparacion"];
export type ReporteDatoBody = Schemas["ReporteDatoBody"];
export type ReporteDatoResult = Schemas["ReporteDatoResult"];
export type TipoReporte = ReporteDatoBody["tipo"];

// Filtros globales que el Investigador aplica al corpus: el mismo objeto va a
// `POST /search/semantic` y a `POST /ask`. Es la intersección de los dos
// esquemas, así que `npm run typecheck` falla si uno de los contratos deja de
// aceptarlo. Con `Record<string, unknown>` las listas llegaban a un `ccaa` de
// `/ask` que era `str | None`, y preguntar con filtros daba 422.
type CampoFiltroCorpus = "ccaa" | "tecnologia" | "fecha_desde" | "fecha_hasta";
export type FiltrosCorpus = Pick<Schemas["AskRequest"], CampoFiltroCorpus> &
  Pick<Schemas["SemanticSearchRequest"], CampoFiltroCorpus>;
// Lo mismo más `interpretar`, que también comparten los dos contratos. Va
// aparte y opcional: el generador marca como obligatorio un booleano con valor
// por defecto, y quien no lo manda quiere justo ese valor.
export type OpcionesCorpus = FiltrosCorpus &
  Partial<Pick<Schemas["AskRequest"], "interpretar"> & Pick<Schemas["SemanticSearchRequest"], "interpretar">>;

// Búsqueda del Investigador (`POST /search/semantic`).
export type SemanticSearchRequest = Schemas["SemanticSearchRequest"];
export type SemanticSearchResponse = Schemas["SemanticSearchResponse"];
export type SemanticHit = Schemas["SemanticHit"];
export type Interpretacion = Schemas["Interpretacion"];
export type TramoTexto = Schemas["TramoTexto"];
export type PasajePliego = Schemas["PasajePliego"];
