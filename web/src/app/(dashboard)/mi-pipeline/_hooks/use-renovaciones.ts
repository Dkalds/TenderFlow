"use client";

/**
 * Datos, corte y acciones de la pestaña Renovaciones de la Agenda.
 *
 * Los KPIs son totales del dataset completo servidos por el backend y la tabla
 * es el top-N que el servidor ya devuelve ordenado (ADR-014). En el
 * navegador sólo se pinta `_score` (misma fórmula que
 * `tests/test_renovaciones_score.py`), el filtro local y el cruce `_propio`.
 */

import * as React from "react";
import { useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { useQuery } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { useCreatePursuit, useLicitacionesConPursuit } from "@/hooks/use-pursuits";
import { useCartera } from "@/hooks/use-cartera";
import { useValorDiferido } from "@/hooks/use-valor-diferido";
import { useOrganizationStore } from "@/hooks/use-organization";
import { fetchWithAuth } from "@/lib/api-client";
import type { Renovacion, RenovacionesResult, RenovacionesResumenResult } from "@/lib/api-types";
import { renovacionesKeys } from "@/lib/query-keys";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { opportunityScore } from "@/lib/opportunity-score";
import { useSegmentoRenovaciones } from "./use-segmento-renovaciones";

export const HORIZONTES = [
  { value: "3", label: "3 meses" },
  { value: "6", label: "6 meses" },
  { value: "12", label: "12 meses" },
  { value: "24", label: "24 meses" },
];

const MESES_POR_DEFECTO = "6";
const PARAM_MESES = "meses";
const PARAM_BUSQUEDA = "renovacion_q";
/** `0` quita los que ya acabaron y pueden estar en prórroga. Lo escribe también `Segmento.ruta`, en la API. */
const PARAM_PRORROGA = "en_prorroga";
const PARAM_ORDEN = "orden";

/** Por lo que se ordena la lista, en el servidor y sobre toda la ventana. */
export type OrdenRenovaciones = "score" | "concurso";

/** Lo que no es el valor por defecto va en la URL, que es de donde se lee. */
function escribirEnLaUrl(param: string, valor: string | null) {
  const actuales = queryActual();
  if (valor == null) actuales.delete(param);
  else actuales.set(param, valor);
  reemplazarQuery(actuales);
}
const setOrden = (orden: OrdenRenovaciones) => escribirEnLaUrl(PARAM_ORDEN, orden === "score" ? null : orden);
const setEnProrroga = (incluir: boolean) => escribirEnLaUrl(PARAM_PRORROGA, incluir ? null : "0");

/** Cuántas oportunidades pide la tabla (top-N ordenado por score en SQL). */
export const TOP_OPORTUNIDADES = 200;

/** Misma escala que `DIAS_POR_MES` en `db/repositories/renovaciones.py`. */
const DIAS_POR_MES = 30;

/** Qué relación tiene ya tu organización con el contrato que vence. */
export type MarcaPropia = "cartera" | "anticipada";

/** Fila de la tabla: lo que sirve el endpoint más lo que se deriva por fila. */
export type RenovacionRow = Renovacion & { _score: number; _propio: MarcaPropia | null };

/** La ventana pedida por la URL, o la de por defecto si no es una de las cuatro. */
function horizonteDeLaUrl(valor: string | null | undefined): string {
  return HORIZONTES.some((h) => h.value === valor) ? (valor as string) : MESES_POR_DEFECTO;
}

export function useRenovaciones() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const urlMeses = horizonteDeLaUrl(searchParams?.get(PARAM_MESES));
  const urlBusqueda = searchParams?.get(PARAM_BUSQUEDA) ?? "";
  const enProrroga = searchParams?.get(PARAM_PRORROGA) !== "0";
  const orden: OrdenRenovaciones = searchParams?.get(PARAM_ORDEN) === "concurso" ? "concurso" : "score";

  // El horizonte recuerda lo último escrito en la URL para ignorar el eco
  // asíncrono de `reemplazarQuery` en `useSearchParams` sin pisar cambios nuevos.
  const [meses, setMesesEstado] = useState(urlMeses);
  const [mesesEscrito, setMesesEscrito] = useState(urlMeses);
  const [prevUrlMeses, setPrevUrlMeses] = useState(urlMeses);
  if (prevUrlMeses !== urlMeses) {
    setPrevUrlMeses(urlMeses);
    if (urlMeses !== mesesEscrito) {
      setMesesEstado(urlMeses);
      setMesesEscrito(urlMeses);
    }
  }

  const setMeses = React.useCallback((nuevo: string) => {
    setMesesEstado(nuevo);
    setMesesEscrito(nuevo);
    const actuales = queryActual();
    if ((actuales.get(PARAM_MESES) ?? MESES_POR_DEFECTO) === nuevo) return;
    if (nuevo === MESES_POR_DEFECTO) actuales.delete(PARAM_MESES);
    else actuales.set(PARAM_MESES, nuevo);
    // `replace` y no `push`, como el conmutador de vistas: ajustar el corte no
    // es navegar, y sin pasar por el servidor (`lib/url-superficial.ts`).
    reemplazarQuery(actuales);
  }, []);

  // La búsqueda refleja el valor tras 300 ms sin navegar e ignora el eco
  // asíncrono de sus propias escrituras mientras el usuario sigue tecleando.
  const escribirBusquedaUrl = React.useCallback((valor: string) => {
    const actuales = queryActual();
    if ((actuales.get(PARAM_BUSQUEDA) ?? "") === valor) return;
    if (valor) actuales.set(PARAM_BUSQUEDA, valor);
    else actuales.delete(PARAM_BUSQUEDA);
    reemplazarQuery(actuales);
  }, []);
  const { valor: empresaSearch, cambiar: setEmpresaSearch } = useValorDiferido(urlBusqueda, escribirBusquedaUrl, 300);

  // Anticipar: abre un pursuit sobre el contrato que vence, antes de que la
  // relicitación se publique. Mismo flujo de creación que el Radar; Pendiente
  // deja de listar la renovación en cuanto existe el pursuit.
  const createPursuit = useCreatePursuit({ errorTitle: "No se pudo anticipar la renovación" });
  const setActiveOrganizationId = useOrganizationStore((state) => state.setActiveOrganizationId);
  const anticipar = React.useCallback(
    async (licitacionId: string) => {
      try {
        const pursuit = await createPursuit.mutateAsync({ licitacion_id: licitacionId });
        setActiveOrganizationId(pursuit.organization_id);
        toast.success("Renovación anticipada como oportunidad");
        router.push(`/oportunidades/${pursuit.id}`);
      } catch {
        // El aviso lo da el global de mutaciones, con el título del hook (D6).
      }
    },
    [createPursuit, router, setActiveOrganizationId],
  );

  // Los mismos filtros para la lista y para los totales: el resumen de otro
  // conjunto que el de la tabla sería una cifra que no es de lo que se mira.
  const segmento = useSegmentoRenovaciones();
  const segmentoQs = new URLSearchParams({ months: meses, ...segmento.params }).toString();
  const lista = { ...segmento.params, order_by: orden, ...(enProrroga && { en_prorroga: "true" }) };

  const {
    data,
    isLoading,
    error,
    refetch: recargarLista,
  } = useQuery<RenovacionesResult>({
    queryKey: renovacionesKeys.lista(Number(meses), lista),
    queryFn: () =>
      fetchWithAuth(
        // Esta lista alimenta **solo la tabla virtualizada**; los KPIs de
        // arriba son totales del servidor sobre el dataset completo, y no
        // cuentan los que están en prórroga. El orden lo hace el servidor, así
        // que estas filas son el top-N real de la ventana y no hace falta
        // traerse un sample grande para reordenarlo aquí.
        `/api/v1/competitive/renovaciones?${new URLSearchParams({
          months: meses,
          ...lista,
          limit: String(TOP_OPORTUNIDADES),
        })}`,
      ),
    staleTime: 5 * 60 * 1000,
    // El error lo pinta la vista en línea (PanelError): sin toast además.
    meta: META_ERROR_EN_LINEA,
  });

  const {
    data: resumen,
    isLoading: resumenLoading,
    error: resumenError,
    refetch: refetchResumen,
  } = useQuery<RenovacionesResumenResult>({
    queryKey: renovacionesKeys.resumen(Number(meses), segmento.params),
    queryFn: () => fetchWithAuth(`/api/v1/competitive/renovaciones/resumen?${segmentoQs}`),
    staleTime: 5 * 60 * 1000,
    // El error lo pinta `RenovacionesCartera` en línea (PanelError): sin toast además.
    meta: META_ERROR_EN_LINEA,
  });

  const recargarResumen = React.useCallback(() => {
    void refetchResumen();
  }, [refetchResumen]);

  const recargar = React.useCallback(() => {
    void recargarLista();
    void refetchResumen();
  }, [recargarLista, refetchResumen]);

  /**
   * Qué contratos de la ventana ya son tuyos.
   *
   * Es un cruce **fila a fila** por `licitacion_id` entre dos listas que la API
   * ya sirve —la cartera de la organización y sus oportunidades— y sólo decide
   * qué se pinta en la última celda de cada fila. **De aquí no sale ningún
   * total ni KPI**: los cuatro de arriba son los del resumen del servidor sobre
   * el dataset completo, y contar estas marcas daría un número sobre las 200
   * filas servidas con pinta de total (ADR-014 §1).
   *
   * Sin organización resuelta las dos consultas están deshabilitadas y el mapa
   * queda vacío: la tabla se pinta entera ofreciendo «Anticipar», que es el
   * comportamiento de siempre. Las oportunidades se piden todas, página a
   * página (`useLicitacionesConPursuit`): con solo la primera del listado (50)
   * una organización con más se quedaba sin la marca de las que no cabían.
   */
  const cartera = useCartera();
  const conPursuit = useLicitacionesConPursuit();
  const marcasPropias = useMemo(() => {
    const marcas = new Map<string, MarcaPropia>();
    for (const licitacionId of conPursuit.data?.keys() ?? []) marcas.set(licitacionId, "anticipada");
    // La cartera pisa a la oportunidad a propósito: si el contrato es tuyo, su
    // renovación se prepara desde `Oportunidades → Contratos`, no con el
    // «Anticipar» de esta tabla.
    for (const contrato of cartera.data ?? []) marcas.set(contrato.licitacion_id, "cartera");
    return marcas;
  }, [cartera.data, conPursuit.data]);

  const horizonteDias = Number(meses) * DIAS_POR_MES;

  // El score ya no ordena —eso lo hace el SQL— pero sí se pinta: la columna
  // "Oportunidad" muestra cada fila relativa al máximo del top servido, y para
  // eso hace falta el número. Misma fórmula que la del backend, fijada por
  // tests/test_renovaciones_score.py.
  const scored = useMemo(
    () =>
      (data?.items ?? []).map((r) => ({
        ...r,
        _score: opportunityScore({
          riesgoCambio: r.riesgo_cambio,
          importe: r.importe_adjudicado,
          diasRestantes: r.dias_restantes,
          horizonteDias,
        }),
        _propio: marcasPropias.get(r.licitacion_id) ?? null,
      })),
    [data, horizonteDias, marcasPropias],
  );

  // Búsqueda local sobre el top servido; conserva el orden del servidor.
  const items = useMemo(() => {
    if (!empresaSearch) return scored;
    const q = empresaSearch.toLowerCase();
    return scored.filter(
      (r) =>
        (r.empresa ?? "").toLowerCase().includes(q) ||
        (r.organo_contratacion ?? "").toLowerCase().includes(q) ||
        (r.titulo ?? "").toLowerCase().includes(q),
    );
  }, [scored, empresaSearch]);

  // Referencia del badge: el máximo del top completo, no el del subconjunto
  // filtrado — si no, escribir en la caja de búsqueda reescalaría la columna.
  const maxScore = useMemo(() => scored.reduce((m, r) => Math.max(m, r._score), 0), [scored]);

  const topCartera = useMemo(
    () =>
      (resumen?.items ?? []).slice(0, 10).map((r) => ({
        empresa: r.empresa ?? "—",
        importe: r.importe_en_juego,
        contratos: r.contratos_venciendo,
      })),
    [resumen],
  );

  return {
    segmento,
    meses,
    setMeses,
    orden,
    setOrden,
    enProrroga,
    setEnProrroga,
    empresaSearch,
    setEmpresaSearch,
    isLoading,
    error,
    recargar,
    resumenLoading,
    resumenError,
    recargarResumen,
    items,
    completa: data != null && scored.length < TOP_OPORTUNIDADES,
    maxScore,
    // Los KPIs son totales del dataset completo servidos por el backend, no una
    // agregación sobre la página cargada (ADR-014 §2).
    totales: resumen?.totales,
    topCartera,
    anticipar,
    abrirDetalle: abrirFicha,
  };
}

export type Renovaciones = ReturnType<typeof useRenovaciones>;
