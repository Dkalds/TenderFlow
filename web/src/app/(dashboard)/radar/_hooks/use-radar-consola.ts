"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { toast } from "@/lib/toast";
import { type FiltroEtiqueta, useFiltroEtiqueta } from "@/components/etiquetas/filtro-etiqueta";
import { useHidratado } from "@/hooks/use-hidratado";
import { useCreatePursuit, useExpedientesAbiertos } from "@/hooks/use-pursuits";
import { useSeguimiento } from "@/hooks/use-seguimiento";
import { useOrganizationStore } from "@/hooks/use-organization";
import { useFilters } from "@/lib/filters";
import type { RadarDismissalsResult } from "@/lib/api-types";
import { getJSON, setJSON } from "@/lib/storage";
import {
  type AccionAplazar,
  type OpcionesDescarte,
  type RadarTender,
  type ScoringSignals,
  esBandaConocida,
  useDismissRadarTender,
  useRadarDismissals,
  useRadarFollowedTenders,
  useRestoreRadarTender,
} from "@/hooks/use-radar";
import { daysLeft } from "@/lib/utils";
import type { SegmentKey } from "./radar-segmentos";
import { useExplicacionesAbiertas } from "./use-explicaciones-abiertas";
import { useFilaActiva } from "./use-fila-activa";
import { type RadarFiltros, useRadarFiltros } from "./use-radar-filtros";
import { type RadarProximasConsola, useRadarProximas } from "./use-radar-proximas";
import { useRadarRanking } from "./use-radar-ranking";
import { type RadarSubcontratasConsola, useRadarSubcontratas } from "./use-radar-subcontratas";
import { avisar, type ConfirmacionRestaurar, useRadarDescartadas } from "./use-radar-descartadas";

/** Estado y acciones de la consola del Radar, fuera del árbol de render. */

export { SEGMENTS, SORTS, type SegmentKey, type SortKey } from "./radar-segmentos";

/** Marca de la última visita, para el punto «nueva» de cada fila. */
const LAST_VISIT_KEY = "radar-last-visit";
const SIN_SEGUIDAS: ReadonlySet<string> = new Set();

export interface RadarConsola extends RadarFiltros {
  rows: RadarTender[];
  active: RadarTender | undefined;
  activeIndex: number;
  /** `null` = todavía no se sabe (evita pintar «0» mientras carga). */
  counts: Record<SegmentKey, number | null>;
  /** Datos de la bandeja «Próximas» (T5), que no comparte forma con las demás. */
  proximas: RadarProximasConsola;
  subcontratas: RadarSubcontratasConsola;
  signals: ScoringSignals | null | undefined;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
  setSelected: React.Dispatch<React.SetStateAction<number>>;
  dismissedCount: number;
  lastVisit: number;
  opening: boolean;
  dismiss: (tender: RadarTender, opciones?: OpcionesDescarte) => void;
  decisiones: RadarDismissalsResult | undefined;
  organizationId: number | null | undefined;
  restaurar: (id: string, equipo: boolean) => void;
  aplazar: (tender: RadarTender, accion: AccionAplazar, dias: number) => void;
  /** Abre la confirmación de `confirmarRestaurar`; no escribe nada. */
  restoreAll: () => void;
  confirmarRestaurar: ConfirmacionRestaurar;
  toggleFollow: (tender: RadarTender) => void;
  /** Aviso con deshacer tras alternar desde `SeguirBoton`. */
  avisarSeguimiento: (tender: RadarTender, ahoraSigue: boolean) => void;
  openPursuit: (tender: RadarTender) => Promise<void>;
  /** F1.3 — anota que se leyó la explicación del score de esta señal. */
  marcarExplicacion: (tender: RadarTender) => void;
  /** F1.6 — filtro por etiqueta de favorito, sobre las filas ya cargadas. */
  etiqueta: FiltroEtiqueta;
  /** El ranking de la vista activa, con su total. */
  ranking: Ranking["vista"]["data"];
  recortadas: Ranking["recortadas"];
}

type Ranking = ReturnType<typeof useRadarRanking>;

export function useRadarConsola(): RadarConsola {
  const router = useRouter();
  const filters = useFilters();
  const tecnologia = filters.tecnologias[0] ?? null;
  const filtros = useRadarFiltros();
  const { bandeja, vista, totalTodas, recortadas } = useRadarRanking(tecnologia, filtros);
  const descartes = useRadarDismissals();
  const { data: dismissedIds = [], decisiones, organizationId } = descartes;
  const dismissTender = useDismissRadarTender();
  const restoreTender = useRestoreRadarTender();

  // El mismo estado que pinta `SeguirBoton` en cada fila y en el inspector
  // (ADR-031 §C): el atajo «S» y el botón pasan por el mismo sitio.
  const seguimiento = useSeguimiento("licitacion");
  const createPursuit = useCreatePursuit({ errorTitle: "No se pudo abrir la oportunidad" });
  const setActiveOrganizationId = useOrganizationStore((state) => state.setActiveOrganizationId);

  const { segment, sort, setSegment: setSegmentState } = filtros;
  const dismissed = React.useMemo(() => new Set(dismissedIds), [dismissedIds]);

  // «Nueva» = publicada después de la última vez que se abrió el Radar. El
  // sello se lee una vez al montar y se reescribe al salir, así que la marca
  // sobrevive a la sesión y no se apaga mientras estás mirando la lista.
  // El servidor no lo conoce: mientras hidrata, como si no hubiera visita previa.
  const [visitaGuardada] = React.useState<number>(() => getJSON<number>(LAST_VISIT_KEY, 0));
  const hidratado = useHidratado();
  const lastVisit = hidratado ? visitaGuardada : 0;
  React.useEffect(() => {
    return () => {
      setJSON(LAST_VISIT_KEY, Date.now());
    };
  }, []);

  // El marco (ficha flotante) lo pide antes: puede estar ya en caché sin que el servidor lo pintara.
  const followedIds = hidratado ? seguimiento.ids : SIN_SEGUIDAS;

  const all = React.useMemo(() => vista.data?.items ?? [], [vista.data]);

  const restore = React.useCallback(
    (idExterno: string, equipo = false) => restoreTender.mutate(equipo ? { idExterno, equipo } : idExterno),
    [restoreTender],
  );
  // El ranking es un top-24 sin descartadas en el que una seguida puede no
  // entrar: los dos segmentos se hidratan por id y cuentan el total real (con 9
  // seguidas y 6 fuera del corte, «Siguiendo» decía 3).
  const delEquipo = new Set(decisiones?.historial?.filter((d) => d.equipo && d.vigente).map((d) => d.id_externo));
  const descartadas = useRadarDescartadas(dismissedIds, segment === "descartadas", restore, delEquipo, tecnologia);
  const idsSeguidos = React.useMemo(() => [...followedIds].sort(), [followedIds]);
  const seguidas = useRadarFollowedTenders(idsSeguidos, segment === "siguiendo", tecnologia);

  // «Próximas» no tiene score ni plazo y trae su propio total.
  const proximas = useRadarProximas();
  const subcontratas = useRadarSubcontratas(segment === "subcontratas");
  // F1.6 — las etiquetas de un expediente son las de su favorito (`id_externo`).
  const idsVisibles = [...all, ...descartadas.items, ...seguidas.items].map((t) => t.id_externo);
  const etiqueta = useFiltroEtiqueta("favorito", idsVisibles);
  const pasaEtiqueta = etiqueta.pasa;

  const porRevisar = (t: RadarTender) => !dismissed.has(t.id_externo) && !followedIds.has(t.id_externo);
  const counts = {
    bandeja: bandeja.data?.items.filter(porRevisar).length ?? null,
    proximas: proximas.total,
    subcontratas: subcontratas.data?.total ?? null,
    siguiendo: !hidratado || seguimiento.isLoading ? null : followedIds.size,
    descartadas: descartes.data ? descartadas.vigentes.length : null,
    todas: totalTodas,
  };

  const rows = React.useMemo(() => {
    // Se pintan con sus propias filas, que no son un `RadarTender`.
    if (segment === "proximas" || segment === "subcontratas") return [];
    // El backend ya excluyó las descartadas; el filtro cliente cubre la ventana
    // entre la mutación optimista y el refetch del ranking.
    const base = segment === "descartadas" ? descartadas.items : segment === "siguiendo" ? seguidas.items : all;
    const filtered = base.filter((tender) => {
      if (!pasaEtiqueta(tender.id_externo)) return false;
      if (segment === "bandeja") return !dismissed.has(tender.id_externo) && !followedIds.has(tender.id_externo);
      if (segment === "siguiendo") return followedIds.has(tender.id_externo);
      if (segment === "descartadas") return true;
      return !dismissed.has(tender.id_externo);
    });
    return filtered.slice().sort((a, b) => {
      if (sort === "score") return (b.score ?? -1) - (a.score ?? -1);
      if (sort === "plazo") return (daysLeft(a.fecha_limite) ?? 9999) - (daysLeft(b.fecha_limite) ?? 9999);
      return (b.importe ?? 0) - (a.importe ?? 0);
    });
  }, [all, descartadas.items, seguidas.items, segment, sort, dismissed, followedIds, pasaEtiqueta]);

  const cargando =
    vista.isLoading ||
    (segment === "siguiendo" && seguidas.isLoading) ||
    (segment === "descartadas" && descartadas.isLoading);
  const { active, activeIndex, setSelected } = useFilaActiva(rows, cargando, useExpedientesAbiertos());

  const setSegment = React.useCallback(
    (next: SegmentKey) => {
      setSegmentState(next);
      setSelected(0);
    },
    [setSegmentState, setSelected],
  );

  const { marcar: marcarExplicacion, abierta: explicacionAbierta } = useExplicacionesAbiertas();

  // Descartar, silenciar y posponer son el mismo POST con otra acción. El score y la
  // banda que se tenían delante al decidir viajan con él: después no se reconstruyen.
  const aplazar = React.useCallback(
    (tender: RadarTender, accion?: AccionAplazar, dias?: number, opciones?: OpcionesDescarte) => {
      const titulo = !accion
        ? opciones?.equipo
          ? "Señal descartada para el equipo"
          : "Señal descartada"
        : accion === "silenciar"
          ? `Silenciada ${dias} días`
          : `Te lo recordamos en ${dias} días`;
      dismissTender.mutate(
        {
          idExterno: tender.id_externo,
          score: tender.score,
          banda: esBandaConocida(tender.band) ? tender.band : null,
          desglose: tender.desglose ?? null,
          ...(explicacionAbierta(tender.id_externo) ? { explicacionAbierta: true } : {}),
          ...(accion ? { accion, dias } : {}),
          ...opciones,
        },
        {
          // Tras confirmarse el POST: un «Deshacer» rápido llegaría antes que el alta y se perdería.
          onSuccess: () => {
            avisar(titulo, {
              description: tender.titulo ?? undefined,
              action: { label: "Deshacer", onClick: () => restore(tender.id_externo, opciones?.equipo) },
            });
          },
        },
      );
    },
    [dismissTender, restore, explicacionAbierta],
  );
  const dismiss = React.useCallback(
    // Con X en «Descartadas», lo pospuesto pasaría a descartado para siempre.
    (tender: RadarTender, opciones?: OpcionesDescarte) =>
      dismissed.has(tender.id_externo) ? undefined : aplazar(tender, undefined, undefined, opciones),
    [aplazar, dismissed],
  );

  const { seguir, dejar, alternar } = seguimiento;

  // Deshacer es `seguir`/`dejar` explícito: alternar desde el toast leería un estado ya cambiado.
  const avisarSeguimiento = React.useCallback(
    (tender: RadarTender, ahoraSigue: boolean) => {
      const deshacer = ahoraSigue ? dejar : seguir;
      avisar(ahoraSigue ? "Añadida a seguimiento" : "Dejaste de seguir", {
        description: tender.titulo,
        action: { label: "Deshacer", onClick: () => deshacer(tender.id_externo) },
      });
    },
    [seguir, dejar],
  );

  const toggleFollow = React.useCallback(
    (tender: RadarTender) => avisarSeguimiento(tender, alternar(tender.id_externo)),
    [alternar, avisarSeguimiento],
  );

  const openPursuit = React.useCallback(
    async (tender: RadarTender) => {
      if (createPursuit.isPending) return; // un doble clic abría dos veces
      try {
        const pursuit = await createPursuit.mutateAsync({
          licitacion_id: tender.id_externo,
          // Sella score, banda y desglose: sin él `/pursuits/weights-proposal` no propone nada.
          score_al_abrir: tender.score,
          banda_al_abrir: esBandaConocida(tender.band) ? tender.band : null,
          desglose_al_abrir: tender.desglose ?? null,
        });
        setActiveOrganizationId(pursuit.organization_id);
        toast.success("Oportunidad abierta para el equipo");
        router.push(`/oportunidades/${pursuit.id}`);
      } catch {
        // El aviso lo da el global de mutaciones, con el título del hook (D6).
      }
    },
    [createPursuit, router, setActiveOrganizationId],
  );

  return {
    rows,
    active,
    activeIndex,
    counts,
    proximas,
    subcontratas,
    ...filtros,
    ranking: vista.data,
    recortadas,
    signals: vista.data?.signals,
    isLoading: cargando,
    error: vista.error ?? descartes.error,
    refetch: descartes.error ? descartes.refetch : vista.refetch,
    setSegment,
    setSelected,
    dismissedCount: descartadas.confirmacion.total,
    decisiones,
    organizationId,
    restaurar: restore,
    lastVisit,
    opening: createPursuit.isPending,
    dismiss,
    aplazar,
    restoreAll: descartadas.pedir,
    confirmarRestaurar: descartadas.confirmacion,
    toggleFollow,
    avisarSeguimiento,
    openPursuit,
    marcarExplicacion,
    etiqueta,
  };
}
