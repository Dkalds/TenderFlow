"use client";

import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiGet, apiMutate } from "@/lib/api-client";
import { registrarEvento } from "@/lib/analytics";
import type {
  RadarDismissalBody,
  RadarDismissalsResult,
  ScoredOpportunity,
  ScoringSignalsHealth,
} from "@/lib/api-types";
import { followKeys, pursuitKeys, radarKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

/**
 * Proyección que renderiza el Radar.
 *
 * Se deriva del esquema generado, no se escribe a mano: un campo que la API no
 * envía deja de compilar aquí en vez de aparecer como `undefined` en pantalla.
 */
export type RadarTender = ScoredOpportunity;

/** Cuántas señales de tus alertas trae el Radar de una vez. */
const LIMITE_ALERTAS = 100;

/** De qué señales está hecho el score que se está mostrando. */
export type ScoringSignals = ScoringSignalsHealth;

/** Con `perfil: "error"` calla: de eso ya avisa el Radar. */
export function faltaPerfil(signals: ScoringSignals | null | undefined): boolean {
  return signals?.afinidad_origen === "ninguno" && signals.perfil === "ok";
}

function refrescarTriaje(qc: QueryClient) {
  for (const queryKey of [
    radarKeys.scoring,
    radarKeys.dismissals,
    followKeys.lista("licitacion", "descartar"),
    pursuitKeys.agenda,
    pursuitKeys.weightsProposal,
    pursuitKeys.direccionTodos,
  ]) {
    void qc.invalidateQueries({ queryKey });
  }
}

/**
 * Fuente del Radar: el ranking de mercado, no el listado reordenado.
 *
 * `GET /analytics/scoring?limit=N` devuelve el top-N por potencial comercial
 * sobre todo el corpus abierto. Antes esta lista salía de
 * `GET /licitaciones?limit=24&sort=fecha_publicacion` y se le alineaba el score
 * por id, así que eran "las 24 abiertas más recientes reordenadas" — la UI
 * prometía priorización de mercado y entregaba una ventana cronológica. El
 * cambio fue posible al añadir `fecha_limite` y `tecnologia` a
 * `ScoredOpportunity`, los dos campos que la tarjeta pinta y que obligaban a
 * rehidratar contra el listado.
 *
 * La puntuación y el orden los calcula el backend (ADR-014): aquí no se deriva
 * ninguna dimensión ni se reordena nada.
 *
 * El filtro por tecnología viaja en la query, no se aplica al ranking recibido:
 * el top-24 tiene que ser el de esa tecnología. Filtrándolo en el cliente, con
 * 13 licitaciones SAP vivas entre 1.643, el top-24 global no traía ninguna y la
 * bandeja salía vacía bajo una cabecera que prometía lo contrario.
 *
 * Lo mismo vale para los descartes (`exclude_dismissed`): quitarlos aquí dejaba
 * la bandeja vacía a quien triaba las 24, porque seguían ocupando su plaza en
 * el corte. El backend los excluye antes de ordenar y el hueco lo ocupa la
 * señal siguiente.
 *
 * Y para lo que ya es una oportunidad del equipo (`exclude_con_oportunidad`):
 * está decidido y tiene su propia pantalla. `conOportunidad` lo deja dentro, con
 * su `pursuit_id`, para la vista «Todas».
 *
 * Con `deMisAlertas` no es una selección del mercado sino una lista que hay que
 * acabar: por eso pide más filas, y `total` dice si aun así se queda corta.
 *
 * `paraTi` deja solo lo que encaja con «Qué busco» de Mi perfil.
 */
export function useRadar(
  tecnologia: string | null = null,
  soloElegibles = false,
  deMisAlertas = false,
  {
    conOportunidad = false,
    paraTi = false,
    enabled = true,
  }: { conOportunidad?: boolean; paraTi?: boolean; enabled?: boolean } = {},
) {
  const organizationId = useActiveOrganizationId();
  const scoring = useQuery({
    queryKey: radarKeys.scopedScoring(organizationId, tecnologia, soloElegibles, deMisAlertas, conOportunidad, paraTi),
    queryFn: async ({ signal }) => {
      const ranking = await apiGet("/api/v1/analytics/scoring", {
        params: {
          query: {
            limit: deMisAlertas ? LIMITE_ALERTAS : 24,
            exclude_dismissed: true,
            exclude_con_oportunidad: !conOportunidad || undefined,
            solo_elegibles: soloElegibles || undefined,
            de_mis_alertas: deMisAlertas || undefined,
            para_ti: paraTi || undefined,
            // `null`/`""` no llegan a la URL: sin tecnología seleccionada el
            // ranking es el global, no el de la tecnología vacía.
            tecnologia: tecnologia || undefined,
            organization_id: organizationId ?? undefined,
          },
        },
        signal,
      });
      // La web se publica antes que la API (ADR-042): una que aún no conoce el
      // filtro lo ignora y devuelve el mercado entero, que no es de tus alertas.
      if (deMisAlertas && ranking.reglas_activas == null)
        throw new Error("El filtro de alertas aún no está disponible.");
      if (paraTi && ranking.terminos_perfil == null) throw new Error("Ahora mismo no se puede leer tu perfil.");
      return ranking;
    },
    // El ranking se puntúa con los pesos del perfil de la organización activa:
    // pedirlo antes de saber cuál es devuelve el orden de la personal.
    enabled: enabled && organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    // La tecnología es un filtro del ámbito: cambiarla dejaba la bandeja en
    // esqueleto hasta que llegaba el ranking nuevo. Se mantiene el anterior
    // mientras tanto (`isLoading` sigue en falso) — `keepPreviousData`, pero
    // sólo dentro de la misma organización (posición 2 de la clave). El ranking
    // de otra no es «el dato de antes»: es el de otro equipo, y pintarlo bajo
    // éste es el parpadeo que `OrganizacionActiva` existe para evitar. Pasa al
    // cambiar de organización y cuando `/organizations` corrige la que
    // `useActiveOrganizationId` había adelantado.
    // Tampoco vale el de antes al poner o quitar «De mis alertas» o «Para ti»:
    // enseñaría como tuyo lo que no ha encontrado ninguna regla o no es de tu perfil.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === organizationId &&
      previousQuery?.queryKey.includes("alertas", 4) === deMisAlertas &&
      previousQuery?.queryKey.includes("para-ti", 4) === paraTi
        ? previous
        : undefined,
    meta: META_ERROR_EN_LINEA,
  });

  const items: RadarTender[] = scoring.data?.opportunities ?? [];
  const signals = scoring.data?.signals ?? null;

  return {
    data: scoring.data
      ? {
          items,
          signals,
          total: scoring.data.total_scored,
          reglasActivas: scoring.data.reglas_activas,
          terminosPerfil: scoring.data.terminos_perfil,
        }
      : undefined,
    isLoading: scoring.isPending,
    isPlaceholderData: scoring.isPlaceholderData,
    error: scoring.error,
    refetch: scoring.refetch,
  };
}

/**
 * Licitaciones concretas, puntuadas — para los segmentos del Radar que no salen
 * del ranking: las descartadas y las seguidas.
 *
 * El ranking es un top-24 (`useRadar`): las descartadas ya no vienen en él
 * (`exclude_dismissed`), y una seguida fuera del corte tampoco. Contar o pintar
 * esos segmentos sobre el ranking decía «sigues 3» a quien seguía 9. Se usa el
 * modo page-aligned (`ids=`), el mismo que alinea el score del listado de
 * Detalle: puntúa exactamente esas licitaciones sin recortar por plazo ni por
 * estado, que es lo que hace falta para repasarlas.
 */
const MAX_HIDRATADAS = 200;

type SegmentoPorIds = "dismissed-tenders" | "followed-tenders";

// `tecnologia` no filtra: puntúa con ella, como el ranking y la ficha de al lado.
function useScoringPorIds(
  segmento: SegmentoPorIds,
  ids: readonly string[],
  enabled: boolean,
  tecnologia: string | null,
) {
  const organizationId = useActiveOrganizationId();
  const visibles = ids.slice(0, MAX_HIDRATADAS);
  const query = useQuery({
    queryKey: radarKeys.porIds(segmento, organizationId, visibles, tecnologia),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/analytics/scoring", {
        params: {
          query: {
            ids: visibles.join(","),
            tecnologia: tecnologia ?? undefined,
            organization_id: organizationId ?? undefined,
          },
        },
        signal,
      }),
    enabled: enabled && visibles.length > 0 && organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    // Seguir, dejar de seguir o restaurar cambian los ids, y con ellos la clave:
    // sin esto el segmento pasaba por el esqueleto en cada gesto. Mismo criterio
    // que `useRadar`: sólo dentro de la misma organización (posición 2 de
    // `radarKeys.porIds`; los ids van detrás, y son justo lo que cambia).
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === organizationId ? previous : undefined,
  });
  // El dato previo trae también las que se acaban de quitar (restaurar, dejar
  // de seguir), y con la lista vacía la consulta no se lanza y se quedaría
  // para siempre: sólo se pinta lo que sigue en la lista.
  const vigentes = new Set(visibles);

  return {
    items: (query.data?.opportunities ?? []).filter((t) => vigentes.has(t.id_externo)) as RadarTender[],
    isLoading: query.isPending && enabled && visibles.length > 0,
  };
}

export function useRadarDismissedTenders(ids: readonly string[], enabled: boolean, tecnologia: string | null = null) {
  return useScoringPorIds("dismissed-tenders", ids, enabled, tecnologia);
}

export function useRadarFollowedTenders(ids: readonly string[], enabled: boolean, tecnologia: string | null = null) {
  return useScoringPorIds("followed-tenders", ids, enabled, tecnologia);
}

/** Señales que el usuario descartó, persistidas server-side. */
export function useRadarDismissals() {
  const organizationId = useActiveOrganizationId();
  const query = useQuery({
    queryKey: radarKeys.descartes(organizationId),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/radar/dismissals", {
        signal,
        params: { query: { organization_id: organizationId ?? undefined } },
      }),
    enabled: organizacionResuelta(organizationId),
    staleTime: 60_000,
  });
  return { ...query, data: query.data?.ids, decisiones: query.data, organizationId };
}

/**
 * Qué se descarta, y con qué puntuación delante.
 *
 * `score` y `banda` son los que el usuario TENÍA EN PANTALLA al decidir, no los
 * de ahora: el backend no los recalcula porque el score se computa en vivo sobre
 * el universo del día y los pesos del perfil, así que preguntárselo después daría
 * otro número. Sin ellos no hay forma de saber si el Radar prioriza bien, y el
 * dato es irrecuperable a posteriori (revisión `v93`).
 *
 * Son opcionales porque hay una superficie que descarta sin tener el score
 * delante —la Agenda (`/mi-pipeline`)—, y descartar no puede depender de poder
 * medirlo. Ahí la fila queda con `null`, que significa «no se supo».
 */
/**
 * Vocabulario cerrado de bandas, el mismo que `_band()` en
 * `services/analytics/scoring.py` y que valida `RadarDismissalBody`.
 *
 * Se escribe a mano y no sale de `@/generated/api.d.ts` porque el esquema tipa
 * `ScoredOpportunity.band` como `string` a secas: es el backend quien tendría
 * que declararlo `Literal`, y hacerlo es un cambio de contrato aparte. Mientras
 * tanto, esta unión es lo que impide mandar una etiqueta inventada — el
 * servidor la rechazaría con 422 y el descarte se perdería.
 */
export type BandaScore = "Caliente" | "Atractiva" | "Tibia" | "Descarte";

const BANDAS: readonly string[] = ["Caliente", "Atractiva", "Tibia", "Descarte"];

/**
 * ¿Es esta cadena una banda del vocabulario, o algo que no sabemos leer?
 *
 * El esquema tipa `band` como `string`, así que una banda nueva en el backend
 * llegaría aquí sin que TypeScript dijera nada. Ante una que no reconocemos se
 * manda `null` —«no se supo»— en vez de propagarla: el servidor la rechazaría
 * con 422 y el usuario perdería el descarte por un problema de telemetría.
 */
export function esBandaConocida(valor: string | null | undefined): valor is BandaScore {
  return typeof valor === "string" && BANDAS.includes(valor);
}

/**
 * Qué pidió el usuario al quitar la señal de la bandeja (F5.6).
 *
 * `descartar` no caduca; `silenciar` y `posponer` necesitan `dias` y las dos
 * la ocultan hasta esa fecha. Sólo `posponer` deja además un recordatorio.
 */
export type AccionDescarte = "descartar" | "silenciar" | "posponer";

/** Las dos acciones que caducan: ocultan la señal hasta dentro de `dias` días. */
export type AccionAplazar = Exclude<AccionDescarte, "descartar">;

export type OpcionesDescarte = Partial<Pick<RadarDismissalBody, "motivo" | "revisar_si" | "equipo">>;
export type DescarteRadar = OpcionesDescarte & {
  idExterno: string;
  score?: number | null;
  banda?: BandaScore | null;
  /** Desglose por dimensión del mismo score: la propuesta de pesos por triaje lo compara. */
  desglose?: Record<string, number> | null;
  accion?: AccionDescarte;
  /** Obligatorio para `silenciar` y `posponer`; el servidor lo valida. */
  dias?: number;
  /**
   * F1.3 — la explicación del score de esta señal se abrió antes de triarla.
   * Sólo telemetría: no viaja al servidor.
   */
  explicacionAbierta?: boolean;
};

/**
 * Descartar / deshacer, con actualización optimista.
 *
 * El descarte vivía en `React.useState`: el usuario triaba 24 señales,
 * recargaba, y volvían las 24 (invariante 2 de `frontend-data-invariants.md`).
 */
export function useDismissRadarTender() {
  const qc = useQueryClient();
  const organizationId = useActiveOrganizationId();
  const key = radarKeys.descartes(organizationId);
  return useMutation({
    mutationKey: key,
    mutationFn: ({
      idExterno,
      score,
      banda,
      desglose,
      accion = "descartar",
      dias,
      motivo,
      revisar_si,
      equipo = false,
    }: DescarteRadar) => {
      if (organizationId === undefined) throw new Error("Espera a que se cargue la organización.");
      return apiMutate<RadarDismissalsResult>("POST", "/api/v1/radar/dismissals", {
        id_externo: idExterno,
        organization_id: organizationId,
        motivo,
        revisar_si,
        equipo,
        score: score ?? null,
        banda: banda ?? null,
        desglose: desglose ?? null,
        accion,
        // `dias` no viaja en `descartar`: el servidor lo rechaza con 422 si
        // llega, precisamente para que «silenciar sin días» no acabe siendo un
        // descarte permanente que el usuario cree temporal.
        dias: accion === "descartar" ? null : (dias ?? null),
      } satisfies RadarDismissalBody);
    },
    onMutate: async ({ idExterno }: DescarteRadar) => {
      await qc.cancelQueries({ queryKey: key });
      const previous = qc.getQueryData<RadarDismissalsResult>(key);
      qc.setQueryData<RadarDismissalsResult>(key, (old) =>
        old && !old.ids.includes(idExterno) ? { ...old, ids: [idExterno, ...old.ids] } : old,
      );
      return { previous };
    },
    meta: { errorTitle: "No se pudo quitar la señal de la bandeja" },
    onError: (_err, _descarte, ctx) => {
      qc.setQueryData(key, ctx?.previous);
    },
    onSuccess: (result, { accion = "descartar", explicacionAbierta }) => {
      qc.setQueryData(key, result);
      // Se mide el descarte confirmado por el servidor, no el optimista de
      // `onMutate`: un rollback dejaría contada una decisión que no ocurrió.
      // Las tres acciones se separan porque miden cosas distintas: descartar
      // es desinterés definitivo, silenciar temporal y posponer trabajo
      // aplazado.
      registrarEvento("radar_triaje", {
        accion,
        ...(explicacionAbierta ? { explicacion_abierta: "si" as const } : {}),
      });
    },
    onSettled: () => refrescarTriaje(qc),
  });
}

export function useRestoreRadarTender() {
  const qc = useQueryClient();
  const organizationId = useActiveOrganizationId();
  type Restaurar = string | { idExterno: string; equipo: boolean };
  const mutation = useMutation({
    mutationFn: ({ destino, org }: { destino: Restaurar; org: typeof organizationId }) => {
      if (org === undefined) throw new Error("Espera a que se cargue la organización.");
      const id = typeof destino === "string" ? destino : destino.idExterno;
      const query = new URLSearchParams();
      if (org !== null) query.set("organization_id", String(org));
      if (typeof destino !== "string" && destino.equipo) query.set("equipo", "true");
      return apiMutate<void>("DELETE", `/api/v1/radar/dismissals/${encodeURIComponent(id)}?${query}`);
    },
    meta: { errorTitle: "No se pudo recuperar la señal" },
    // Recuperar dice cuánto se arrepiente la gente del triaje: si sube, es que
    // la tarjeta no da suficiente para decidir de un vistazo.
    onSuccess: () => {
      registrarEvento("radar_triaje", { accion: "recuperar" });
    },
    onSettled: () => refrescarTriaje(qc),
  });
  // «Deshacer» puede ejecutarse después de cambiar de equipo.
  return {
    ...mutation,
    mutate: (destino: Restaurar) => mutation.mutate({ destino, org: organizationId }),
    mutateAsync: (destino: Restaurar) => mutation.mutateAsync({ destino, org: organizationId }),
  };
}
