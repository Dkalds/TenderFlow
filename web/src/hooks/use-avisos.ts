"use client";

/**
 * La bandeja de la campana: consultas, lectura y destino de cada aviso.
 *
 * La campana enseña **solo lo tuyo** (decisión de producto del 2026-10-12):
 * lo que el canal `in_app` del outbox y los productores directos dejan para ti
 * en la organización activa —alertas de tus reglas, cambios en lo que sigues,
 * menciones, tareas y plazos de tus oportunidades, avisos de tu organización—.
 * Las novedades del mercado, sus contadores y el SSE de licitaciones nuevas
 * salieron de aquí: no son de nadie en concreto y las cubre el Resumen.
 *
 * Vive aparte del componente porque lo comparten la vista previa del menú y el
 * panel «Ver todas», y porque así se prueba sin montar el menú de Radix.
 *
 * Llamadas directas y no los hooks de otros espacios (`use-mi-watchlist`,
 * `use-radar`): la campana está en todas las pantallas, y arrastrar esos
 * módulos al bundle común por un par de botones encarece la primera carga de
 * cada ruta. Por eso pausar una regla y aplazar un expediente son funciones
 * sueltas y no mutaciones de esos módulos.
 */

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { ANCLA_CAMBIOS } from "@/lib/documento-nuevo";
import { organizacionResuelta, type OrganizacionActiva } from "@/hooks/use-organization";
import { avisosKeys, pursuitKeys, radarKeys, watchlistKeys } from "@/lib/query-keys";
import { RUTA_RADAR_ALERTAS } from "@/lib/radar-alertas";

export type Aviso = Schemas["AlertItem"];
export type PaginaAvisos = Schemas["AlertasPagina"];
export type EstadoLectura = "todas" | "sin_leer" | "leidas";

/** Cuántos avisos enseña el menú; el resto, en «Ver todas». */
export const AVISOS_EN_VISTA_PREVIA = 8;
/** Tamaño de página de «Ver todas». */
export const AVISOS_POR_PAGINA = 20;

/** Una página de la bandeja de la organización activa. */
export function useAvisos(
  organizationId: OrganizacionActiva,
  {
    estado = "todas",
    limit = AVISOS_EN_VISTA_PREVIA,
    offset = 0,
    refetchInterval,
    enabled = true,
  }: {
    estado?: EstadoLectura;
    limit?: number;
    offset?: number;
    refetchInterval?: number;
    enabled?: boolean;
  } = {},
) {
  return useQuery({
    queryKey: avisosKeys.pagina(organizationId, estado, limit, offset),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/notifications/alerts", {
        params: {
          // Un disparo de regla es un aviso, no uno por licitación.
          query: { organization_id: organizationId ?? undefined, estado, limit, offset, agrupadas: true },
        },
        signal,
      }),
    // Preguntar antes de saber la organización sería preguntar por la personal
    // y pintar un distintivo que no es el de la organización que se mira.
    enabled: enabled && organizacionResuelta(organizationId),
    refetchInterval,
    // Que la campana no conteste no es motivo de toast en cada pantalla: el
    // panel «Ver todas» pinta su error en línea, y el menú sigue usable.
    meta: { silent: true },
  });
}

/** Las alertas que resume un aviso: son las que se marcan al abrirlo. */
export function idsDeAviso(aviso: Aviso): number[] {
  return aviso.ids?.length ? aviso.ids : [aviso.id];
}

/** Si el aviso habla de varias licitaciones, las que encontró una regla a la vez. */
export function esDeVarias(aviso: Aviso): boolean {
  return idsDeAviso(aviso).length > 1;
}

/** Al abrir uno de varias: el Radar en caché puede ser de antes de lo que anuncia. */
export function refrescarRadarDeAviso(queryClient: QueryClient, aviso: Aviso) {
  if (esDeVarias(aviso)) void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
}

/** La segunda línea de un aviso; en uno de varias licitaciones, la primera y cuántas más. */
export function detalleDeAviso(aviso: Aviso): string | null {
  if (!aviso.body || !esDeVarias(aviso)) return aviso.body ?? null;
  return `${aviso.body} · y ${idsDeAviso(aviso).length - 1} más`;
}

/**
 * Pinta como leídos los avisos de todas las páginas en caché, antes de que
 * conteste el servidor: el punto azul y el número tienen que reaccionar al clic,
 * no a la vuelta de la red. La invalidación posterior trae la verdad.
 */
function marcarEnCache(queryClient: QueryClient, ids: ReadonlySet<number> | "todos") {
  queryClient.setQueriesData<PaginaAvisos>({ queryKey: avisosKeys.alertas }, (pagina) => {
    if (!pagina) return pagina;
    let recienLeidos = 0;
    const items = pagina.items.map((aviso) => {
      if (aviso.read || (ids !== "todos" && !idsDeAviso(aviso).every((id) => ids.has(id)))) return aviso;
      recienLeidos += 1;
      return { ...aviso, read: true };
    });
    const sinLeer = ids === "todos" ? 0 : Math.max(0, pagina.sin_leer - recienLeidos);
    return { ...pagina, items, sin_leer: sinLeer };
  });
}

/**
 * Marcar como leído: un aviso al abrirlo, o todos con la acción explícita.
 *
 * `organization_id` viaja siempre: sin él el servidor resuelve la organización
 * personal y la marca no tocaría los avisos que se están viendo.
 */
export function useMarcarLeidos(organizationId: OrganizacionActiva) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (objetivo: { ids: number[] } | "todos") =>
      apiMutate("POST", "/api/v1/notifications/alerts/read", {
        ...(objetivo === "todos" ? { all: true } : { ids: objetivo.ids }),
        organization_id: organizationId ?? undefined,
      }),
    onMutate: (objetivo) => {
      marcarEnCache(queryClient, objetivo === "todos" ? "todos" : new Set(objetivo.ids));
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: avisosKeys.alertas }),
    meta: { errorTitle: "No se pudo marcar como leído" },
  });
}

/**
 * `type` de los avisos de caducidad de la documentación acreditativa
 * (`organizacion.documento_caduca` en `shared/events.py`). No traen expediente:
 * su sitio es el perfil de capacidad de la organización.
 */
export const TIPO_DOCUMENTACION_CADUCA = "documentacion_caduca";

/** `type` de «Documento nuevo en un expediente que sigues» (`shared/events.py`). */
const TIPO_DOCUMENTO_NUEVO = "licitacion_documento_nuevo";

/** `type` de un comentario y de una mención en una oportunidad (`shared/events.py`). */
const TIPOS_CONVERSACION = ["pursuit_comentada", "pursuit_mencion"];

/**
 * A dónde lleva abrir un aviso, o `null` si no tiene destino propio.
 *
 * Si el expediente ya es una oportunidad del equipo, el destino útil es su
 * ficha —donde está la decisión y el cierre—, no el inspector del catálogo. Un
 * comentario o una mención se leen en su pestaña «Conversación».
 * `destino` lo trae el aviso que habla de varios contratos (los que vencen en
 * tu segmento): es el listado ya filtrado con el que se escribió.
 * Un documento nuevo es la excepción: lo que se quiere ver es qué cambió, y eso
 * tiene su bloque en la ficha completa de la licitación.
 * Lo que una regla encontró de golpe se revisa en el Radar, no de una en una.
 */
export function destinoDeAviso(aviso: Aviso): string | null {
  if (esDeVarias(aviso)) return RUTA_RADAR_ALERTAS;
  if (aviso.type === "rule_sin_revision") return "/mi-watchlist";
  if (aviso.licitacion_id && aviso.type.startsWith(TIPO_DOCUMENTO_NUEVO)) {
    return `/detalle?lic=${encodeURIComponent(aviso.licitacion_id)}&ficha=completa#${ANCLA_CAMBIOS}`;
  }
  if (aviso.pursuit_id != null) {
    const conversacion = TIPOS_CONVERSACION.some((tipo) => aviso.type.startsWith(tipo));
    return `/oportunidades/${aviso.pursuit_id}${conversacion ? "?tab=conversacion" : ""}`;
  }
  if (aviso.licitacion_id) return `/detalle?lic=${encodeURIComponent(aviso.licitacion_id)}`;
  if (aviso.destino) return aviso.destino;
  if (aviso.type.startsWith(TIPO_DOCUMENTACION_CADUCA)) return "/equipo?tab=organizacion#capacidad";
  return null;
}

type Regla = Schemas["WatchlistRuleOut"];
/**
 * Al pausar no se cambia quién ve la regla. El resto es obligatorio: el PUT borra
 * lo que no llega, y un criterio nuevo de la API no compila hasta que se mande.
 */
type CuerpoRegla = Required<Omit<Schemas["WatchlistRuleBody"], "visibility">>;

/** Lo que `PUT /watchlist/rules/{id}` necesita para no tocar los criterios. */
function cuerpoDe(regla: Regla, activa: boolean, organizationId: OrganizacionActiva): CuerpoRegla {
  return {
    nombre: regla.nombre ?? null,
    keyword: regla.keyword ?? null,
    cpv: regla.cpv ?? null,
    min_importe: regla.min_importe ?? null,
    ccaa: regla.ccaa ?? null,
    frequency: regla.frequency,
    tecnologia: regla.tecnologia ?? null,
    organo: regla.organo ?? null,
    procedimiento: regla.procedimiento ?? null,
    tipo_contrato: regla.tipo_contrato ?? null,
    banda_min: regla.banda_min ?? null,
    plazo_min_dias: regla.plazo_min_dias ?? null,
    max_importe: regla.max_importe ?? null,
    provincia: regla.provincia ?? null,
    cierre_desde: regla.cierre_desde ?? null,
    cierre_hasta: regla.cierre_hasta ?? null,
    max_ofertas_esperadas: regla.max_ofertas_esperadas ?? null,
    solo_relanzadas: regla.solo_relanzadas ?? false,
    ccaas: regla.ccaas ?? [],
    provincias: regla.provincias ?? [],
    cpvs: regla.cpvs ?? [],
    tecnologias: regla.tecnologias ?? [],
    excluir_organos: regla.excluir_organos ?? [],
    excluir_cpvs: regla.excluir_cpvs ?? [],
    // Una regla que dejó de ser del equipo conserva su webhook, y con él el PUT la rechaza.
    webhook_id: regla.visibility === "organization" ? (regla.webhook_id ?? null) : null,
    active: activa,
    organization_id: organizationId ?? null,
  };
}

export type ResultadoPausa = "hecho" | "no_existe" | "sin_cambio" | "baja";

/**
 * Pone en pausa (o reactiva) la regla que disparó una alerta, con el endpoint
 * de reglas de siempre.
 *
 * `PUT /watchlist/rules/{id}` reemplaza los criterios, así que primero se lee
 * la regla tal cual está: mandar solo `active` borraría la palabra clave, el
 * CPV y el resto. No hay lectura de una regla suelta, y por eso se pide el
 * listado (una consulta, el mismo que abre Mi Watchlist); cuesta una petición
 * más, y solo cuando alguien pulsa el botón.
 */
export async function cambiarActivaRegla(
  ruleId: number,
  activa: boolean,
  organizationId: OrganizacionActiva,
): Promise<ResultadoPausa> {
  const { items } = await apiGet("/api/v1/watchlist/rules", {
    params: { query: { organization_id: organizationId ?? undefined } },
  });
  const regla = items.find((r) => r.id === ruleId);
  if (!regla) return "no_existe";
  if (regla.equipo && !regla.equipo.propia) {
    if (activa || !regla.equipo.suscrita) return "sin_cambio";
    await apiMutate("PUT", `/api/v1/watchlist/rules/${ruleId}/equipo`, {
      accion: "baja",
      organization_id: regla.organization_id,
    });
    return "baja";
  }
  if (regla.active === activa) return "sin_cambio";
  await apiMutate("PUT", `/api/v1/watchlist/rules/${ruleId}`, cuerpoDe(regla, activa, organizationId));
  return "hecho";
}

/** Tras pausar o reactivar: Mi Watchlist y el onboarding leen el mismo listado, y el Radar filtra con él. */
export function refrescarReglas(queryClient: QueryClient) {
  void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
  // Se espera a la lista y no a lo que cuelga de ella (lo que vence): si tarda, retenía el siguiente cambio.
  const esLista = ({ queryKey }: { queryKey: readonly unknown[] }) => queryKey.length === 2;
  void queryClient.invalidateQueries({ queryKey: watchlistKeys.rules, predicate: (q) => !esLista(q) });
  return queryClient.invalidateQueries({ queryKey: watchlistKeys.rules, predicate: esLista });
}

/**
 * F5.6 — silenciar o posponer el expediente de un aviso con el backend del
 * Radar (`POST /radar/dismissals`): `silenciar` lo saca del Radar y de la
 * Agenda hasta que vence; `posponer` además lo devuelve como recordatorio ese
 * día.
 */
export function aplazarExpediente(
  idExterno: string,
  accion: "silenciar" | "posponer",
  dias: number,
  organizationId: OrganizacionActiva,
) {
  if (organizationId === undefined) throw new Error("Espera a que se cargue la organización.");
  return apiMutate("POST", "/api/v1/radar/dismissals", {
    id_externo: idExterno,
    organization_id: organizationId,
    score: null,
    banda: null,
    accion,
    dias,
  });
}

/** Tras aplazar o deshacerlo: el Radar y la Agenda dejan de tener, o recuperan, la señal. */
export function refrescarTriaje(queryClient: QueryClient) {
  return Promise.all(
    [radarKeys.dismissals, radarKeys.scoring, pursuitKeys.agenda].map((queryKey) =>
      queryClient.invalidateQueries({ queryKey }),
    ),
  );
}

/** «Deshacer» de `aplazarExpediente` (`DELETE /radar/dismissals/{id}`). */
export function deshacerAplazamiento(idExterno: string, organizationId: OrganizacionActiva) {
  if (organizationId === undefined) throw new Error("Espera a que se cargue la organización.");
  const query = organizationId === null ? "" : `?organization_id=${organizationId}`;
  return apiMutate("DELETE", `/api/v1/radar/dismissals/${encodeURIComponent(idExterno)}${query}`);
}
