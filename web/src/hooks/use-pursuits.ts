"use client";

/**
 * Product workflow API for an organisation's pursuits.
 *
 * Los tipos se derivan del esquema OpenAPI generado, no se copian a mano: un
 * campo que la API deja de enviar (o que nunca envió) rompe el typecheck aquí
 * en vez de llegar a la pantalla como `undefined`.
 */
import { useMutation, useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiMutate, fetchWithAuth, type ApiQueryValue } from "@/lib/api-client";
import { primeraVez, registrarEvento } from "@/lib/analytics";
import { organizacionResuelta, useActiveOrganizationId, type OrganizacionActiva } from "@/hooks/use-organization";
import type {
  PipelineAgendaItem as PipelineAgendaItemDTO,
  PipelineAgendaResponse,
  PursuitCreate,
  PursuitDetail,
  PursuitMetrics as PursuitMetricsDTO,
  PursuitAccion,
  PursuitPlazo,
  PursuitUpdate,
} from "@/lib/api-types";
import { fichaKeys, pursuitKeys, radarKeys } from "@/lib/query-keys";
import { descripcionDeConflicto, META_ERROR_EN_LINEA, type QueryFeedbackMeta } from "@/lib/query-feedback";

export type Pursuit = PursuitDetail;
export type PursuitStatus = Pursuit["status"];

/** Orden del workflow. `satisfies` la ancla al esquema: un estado que el backend
 *  renombre o retire deja de compilar aquí. */
export const PURSUIT_STATUSES = [
  "identified",
  "qualifying",
  "go_no_go",
  "preparing",
  "submitted",
  "won",
  "lost",
  "withdrawn",
] as const satisfies readonly PursuitStatus[];

/**
 * Los tres estados de los que una oportunidad ya no sale por su cuenta. Vive
 * aquí, junto al orden del workflow, y no en la pantalla del tablero: la
 * tarjeta y la ficha también necesitan saber si algo está cerrado.
 */
export const ESTADOS_TERMINALES = ["won", "lost", "withdrawn"] as const satisfies readonly PursuitStatus[];

export type EstadoTerminal = (typeof ESTADOS_TERMINALES)[number];

export function esTerminal(status: PursuitStatus): status is EstadoTerminal {
  return (ESTADOS_TERMINALES as readonly PursuitStatus[]).includes(status);
}

/** Si aún hay oferta que entregar: entregada o cerrada, el plazo de presentación ya no aprieta. */
export function faltaPresentar(status: PursuitStatus): boolean {
  return status !== "submitted" && !esTerminal(status);
}

export type PursuitDecision = Pursuit["decision"];
export type PursuitOutcome = Pursuit["outcome"];
export type PursuitMetrics = PursuitMetricsDTO;
export type CreatePursuitInput = PursuitCreate;
export type UpdatePursuitInput = PursuitUpdate;
export type PipelineAgenda = PipelineAgendaResponse;
export type PipelineAgendaItem = PipelineAgendaItemDTO;
export type AgendaKind = PipelineAgendaItem["kind"];

export { pursuitKeys } from "@/lib/query-keys";

export type { PursuitAccion, PursuitPlazo };

export interface PursuitFilters {
  status?: PursuitStatus;
  responsible_user_id?: number;
  /** Título, referencia o responsable; lo pliega y escapa el servidor. */
  q?: string;
  /** Id de una etiqueta de la organización. */
  etiqueta?: number;
  plazo?: PursuitPlazo;
  /** Abiertas sin presentar que no tienen próxima acción, o la tienen vencida. */
  accion?: PursuitAccion;
  /** Las que no tienen a nadie asignado. */
  sin_responsable?: boolean;
  /** Abiertas que Dirección no suma: sin precio ofertado ni presupuesto sin IVA. */
  sin_importe?: boolean;
  /** Sólo las de este expediente (igualdad exacta del `id_externo`). */
  licitacion_id?: string;
  /** Tamaño de página; sin él, el de la API (50). */
  limit?: number;
}

/**
 * Query del listado. Los valores `undefined` los descarta el serializador del
 * cliente tipado, así que esto equivale al `if (x) params.set(...)` anterior.
 */
function pursuitQuery(filters: PursuitFilters, organizationId: OrganizacionActiva): Record<string, ApiQueryValue> {
  return {
    status: filters.status,
    responsible_user_id: filters.responsible_user_id || undefined,
    q: filters.q || undefined,
    etiqueta: filters.etiqueta || undefined,
    plazo: filters.plazo,
    accion: filters.accion,
    sin_responsable: filters.sin_responsable || undefined,
    sin_importe: filters.sin_importe || undefined,
    licitacion_id: filters.licitacion_id || undefined,
    limit: filters.limit,
    organization_id: organizationId ?? undefined,
  };
}

/** Query común a las vistas de organización que van por el cliente tipado. */
function organizationQuery(organizationId: OrganizacionActiva): Record<string, ApiQueryValue> {
  return { organization_id: organizationId ?? undefined };
}

/**
 * `organizationId === null` no significa "sin datos": el backend resuelve la
 * organización personal automáticamente cuando se omite el parámetro. Por eso
 * una organización resuelta a `null` **sí** lanza la consulta, en vez de
 * quedarse deshabilitada esperando un id explícito.
 *
 * Lo que no se puede hacer es lanzarla antes de saberlo (`undefined`), que es
 * distinto: `/organizations` sigue en vuelo y preguntar ya significa preguntar
 * por la personal. En un listado eso era un parpadeo con las oportunidades de
 * otra organización; en `usePursuit` era un 404 con toast rojo en cada apertura
 * de ficha, corregido medio segundo después por la petición buena. De ahí el
 * `organizacionResuelta` de cada `enabled`.
 *
 * El tablero y la ficha se vuelven a pedir al volver a la pestaña
 * (`CLAVES_FRESCAS_AL_VOLVER` en `components/providers.tsx`): los mueven varias
 * personas y el PATCH lleva `expected_version`.
 */
export function usePursuits(filters: PursuitFilters = {}) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...pursuitKeys.list(filters), organizationId],
    queryFn: ({ signal }) =>
      apiGet("/api/v1/pursuits", { params: { query: pursuitQuery(filters, organizationId) }, signal }),
    enabled: organizacionResuelta(organizationId),
    staleTime: 30_000,
    // Al cambiar un filtro se sigue viendo el resultado anterior hasta que llega
    // el nuevo, en vez de vaciar las seis columnas en cada tecla. Solo dentro de
    // la misma organización: la de otra no puede asomar ni un instante.
    placeholderData: (anterior, consultaAnterior) =>
      consultaAnterior?.queryKey.at(-1) === organizationId ? anterior : undefined,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Tope de `limit` de la API (`MAX_PAGE_LIMIT` en `shared/dto/paginacion.py`). */
const LIMITE_MAXIMO_PAGINA = 500;

/**
 * Los expedientes (`licitacion_id`) que ya tienen oportunidad en la
 * organización activa, **todos**, con el id de la suya: pide `/pursuits` al tope
 * de página y sigue por `offset` hasta `total`. Para marcar filas de otro
 * listado (renovaciones, Investigador), donde la primera página de `usePursuits`
 * dejaba sin marca las que no cabían.
 */
export function useLicitacionesConPursuit() {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: pursuitKeys.licitaciones(organizationId),
    queryFn: async ({ signal }) => {
      const ids = new Map<string, Pursuit["id"]>();
      for (let offset = 0; ;) {
        const pagina = await apiGet("/api/v1/pursuits", {
          params: { query: { ...organizationQuery(organizationId), limit: LIMITE_MAXIMO_PAGINA, offset } },
          signal,
        });
        const items = pagina.items ?? [];
        for (const pursuit of items) ids.set(pursuit.licitacion_id, pursuit.id);
        offset += items.length;
        // Una página vacía corta aunque `total` diga más: si no, un total que
        // cambia entre páginas dejaría el bucle pidiendo para siempre.
        if (items.length === 0 || offset >= pagina.total) return ids;
      }
    },
    enabled: organizacionResuelta(organizationId),
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
}

export function usePursuit(id: string | null) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...pursuitKeys.detail(id ?? ""), organizationId],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams();
      if (organizationId != null) params.set("organization_id", String(organizationId));
      const query = params.toString();
      return fetchWithAuth<Pursuit>(`/api/v1/pursuits/${encodeURIComponent(id!)}${query ? `?${query}` : ""}`, {
        signal,
      });
    },
    enabled: Boolean(id) && organizacionResuelta(organizationId),
    meta: META_ERROR_EN_LINEA,
  });
}

export function invalidatePursuits(queryClient: ReturnType<typeof useQueryClient>, pursuitId?: string) {
  // Se invalidan solo las vistas que dependen del pipeline (tablero, agenda,
  // métricas, cartera, dirección, actividad y esta oportunidad) sin tirar la
  // política de adjuntos, adjuntos/kits/checklists ni `/organizations`.
  const claves: readonly (readonly unknown[])[] = [
    pursuitKeys.lists,
    pursuitKeys.licitacionesTodas,
    pursuitKeys.agenda,
    pursuitKeys.metrics,
    pursuitKeys.carteraTodas,
    pursuitKeys.direccionTodos,
    pursuitKeys.direccionCargaTodas,
    pursuitKeys.actividadTodas,
    pursuitKeys.pulsoTodos,
    pursuitKeys.miBajaTodas,
    pursuitKeys.weightsProposal,
    ...(pursuitId
      ? [
          pursuitKeys.detail(pursuitId),
          pursuitKeys.tasks(pursuitId),
          pursuitKeys.goNoGo(pursuitId),
          pursuitKeys.costes(pursuitId),
          pursuitKeys.documentosKit(pursuitId),
        ]
      : []),
  ];
  return Promise.all(claves.map((queryKey) => queryClient.invalidateQueries({ queryKey })));
}

/**
 * Las escrituras de oportunidad las llaman muchas pantallas, cada una con su
 * frase. El aviso de error es el global de mutaciones; quien llama pasa su
 * título en `meta` (D6) en vez de añadir su propio `toast.error`, que saldría
 * además del global.
 */
export function useCreatePursuit(meta?: QueryFeedbackMeta) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    mutationKey: pursuitKeys.crear,
    meta: { errorTitle: "No se pudo crear la oportunidad", ...meta },
    mutationFn: (input: CreatePursuitInput) =>
      apiMutate<Pursuit>("POST", "/api/v1/pursuits", {
        ...input,
        organization_id: input.organization_id ?? organizationId ?? undefined,
      }),
    onSuccess: (pursuit, input) => {
      // El alta encola la lectura del pliego: el «no está en curso» que dejó en
      // caché la ficha desde la que se abre ya no vale.
      void queryClient.invalidateQueries({ queryKey: fichaKeys.estado(input.licitacion_id) });
      // Y sale del Radar «De mis alertas»: ya está decidida.
      void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
      // Activación: el salto de mirar el mercado a trabajar una oportunidad.
      // Ni el id del pursuit ni el de la organización entran en el evento — el
      // hecho es "alguien se comprometió", no "quién con qué".
      registrarEvento("pursuit_creado", { primera_vez: primeraVez("pursuit") });
      return invalidatePursuits(queryClient, pursuit?.id != null ? String(pursuit.id) : undefined);
    },
  });
}

/** Los expedientes que se están abriendo como oportunidad o se acaban de abrir, se pulse donde se pulse. */
export function useExpedientesAbiertos(): string[] {
  return useMutationState({
    filters: { mutationKey: pursuitKeys.crear, predicate: ({ state }) => state.status !== "error" },
    select: ({ state }) => (state.variables as CreatePursuitInput).licitacion_id,
  });
}

/** `alAceptar` corre con la respuesta del PATCH; la mutación sigue pendiente hasta que acaban las relecturas. */
export function useUpdatePursuit(id: string | number, meta?: QueryFeedbackMeta, alAceptar?: () => void) {
  const queryClient = useQueryClient();
  const pursuitId = String(id);
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle: "No se pudo guardar la oportunidad", errorDescription: descripcionDeConflicto, ...meta },
    mutationFn: (input: UpdatePursuitInput) => {
      const params = new URLSearchParams();
      if (organizationId != null) params.set("organization_id", String(organizationId));
      const query = params.toString();
      return apiMutate<Pursuit>(
        "PATCH",
        `/api/v1/pursuits/${encodeURIComponent(pursuitId)}${query ? `?${query}` : ""}`,
        input,
      );
    },
    onSuccess: (pursuit, input) => {
      // ¿El pipeline se mueve, o se abandona en cuanto se crea? Sólo cuando el
      // parche toca el estado: un PATCH de precio o de responsable no es un
      // avance del workflow y contarlo como tal enmascararía el abandono.
      // F3.1: al cerrar como perdida viaja el motivo codificado (lista cerrada
      // de D37, categórica); la nota de texto libre nunca sale de aquí.
      if (input.status) {
        registrarEvento("pursuit_estado_cambiado", {
          estado: input.status,
          ...(input.status === "lost" && input.outcome_reason_code ? { motivo: input.outcome_reason_code } : {}),
        });
      }
      // Cada fila del Radar dice en qué fase va su oportunidad, y un resultado también la cierra.
      if (input.status || input.outcome) void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
      // La misma clave que lee `usePursuit`, organización incluida: sin ella el
      // detalle se sembraba en una entrada que nadie consulta y la vista se
      // quedaba esperando al refetch de la invalidación.
      queryClient.setQueryData([...pursuitKeys.detail(pursuitId), organizationId], pursuit);
      alAceptar?.();
      return invalidatePursuits(queryClient, pursuitId);
    },
  });
}

/**
 * Mover una oportunidad de fase desde el tablero.
 *
 * `useUpdatePursuit` liga el id al hook, y el tablero no sabe cuál va a
 * arrastrar el usuario hasta que la suelta. Esta variante recibe el id en la
 * mutación; a cambio comparte con aquélla el evento de analítica y la misma
 * invalidación, para que mover una tarjeta y cambiar el estado desde la ficha
 * cuenten igual en el embudo.
 *
 * `expected_version` viaja siempre. Un tablero es de equipo: si alguien movió
 * la misma tarjeta mientras ésta estaba en el aire, el backend rechaza el PATCH
 * en vez de pisar su cambio, y la pantalla deshace su movimiento optimista.
 */
export function useMoverPursuit(meta?: QueryFeedbackMeta, options?: { invalidar?: boolean }) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  const invalidarAlExito = options?.invalidar ?? true;
  const mutation = useMutation({
    meta: { errorTitle: "No se pudo mover la oportunidad", errorDescription: descripcionDeConflicto, ...meta },
    mutationFn: ({ id, ...input }: UpdatePursuitInput & { id: string | number }) => {
      const params = new URLSearchParams();
      if (organizationId != null) params.set("organization_id", String(organizationId));
      const query = params.toString();
      return apiMutate<Pursuit>(
        "PATCH",
        `/api/v1/pursuits/${encodeURIComponent(String(id))}${query ? `?${query}` : ""}`,
        input,
      );
    },
    onSuccess: (pursuit, variables) => {
      if (variables.status) {
        registrarEvento("pursuit_estado_cambiado", {
          estado: variables.status,
          ...(variables.status === "lost" && variables.outcome_reason_code
            ? { motivo: variables.outcome_reason_code }
            : {}),
        });
        void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
      }
      const pursuitId = String(variables.id);
      queryClient.setQueryData([...pursuitKeys.detail(pursuitId), organizationId], pursuit);
      if (!invalidarAlExito) return;
      return invalidatePursuits(queryClient, pursuitId);
    },
  });
  return {
    ...mutation,
    invalidar: () => invalidatePursuits(queryClient),
  };
}

export function usePursuitMetrics() {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...pursuitKeys.metrics, organizationId],
    queryFn: ({ signal }) =>
      apiGet("/api/v1/pursuits/metrics", { params: { query: organizationQuery(organizationId) }, signal }),
    enabled: organizacionResuelta(organizationId),
    staleTime: 60_000,
  });
}

export interface AgendaFilters {
  soloMios: boolean;
  tecnologia: string | null;
  ccaa: string | null;
}

/**
 * Agenda de compromisos de Mi Pipeline.
 *
 * La fusión (pursuits + señales + renovaciones), el orden y las bandas de
 * urgencia vienen del backend; aquí solo se agrupan por la banda ya puesta.
 * El descarte de señales comparte persistencia con el Radar
 * (`/api/v1/radar/dismissals`), así que sus mutaciones invalidan esta query.
 *
 * Es de las pocas consultas que se vuelven a pedir al volver a la pestaña
 * (`CLAVES_FRESCAS_AL_VOLVER` en `components/providers.tsx`).
 */
export function usePipelineAgenda(filters: AgendaFilters) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...pursuitKeys.agenda, filters, organizationId],
    queryFn: ({ signal }) =>
      apiGet("/api/v1/pursuits/agenda", {
        params: {
          query: {
            ...organizationQuery(organizationId),
            // `solo_mios` solo viaja cuando está activo: el backend ya asume
            // `false` y mandarlo vacío ensuciaría la URL cacheada.
            solo_mios: filters.soloMios || undefined,
            tecnologia: filters.tecnologia || undefined,
            ccaa: filters.ccaa || undefined,
          },
        },
        signal,
      }),
    enabled: organizacionResuelta(organizationId),
    staleTime: 30_000,
    // «Sólo mías», la tecnología y la CCAA del ámbito cambian la clave: sin
    // esto, cada cambio devolvía la Agenda al esqueleto. Mismo criterio que
    // `useRadar`: la respuesta anterior se conserva sólo si es de la misma
    // organización (último segmento de la clave).
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[3] === organizationId ? previous : undefined,
    meta: META_ERROR_EN_LINEA,
  });
}
