/**
 * Estado, queries y mutaciones del espacio Mi Watchlist.
 *
 * La página era un único componente cliente de ~970 líneas donde las dos
 * queries, las tres mutaciones, la migración del `localStorage`, el aviso de la
 * baja de correos y todo el marcado compartían cuerpo. Con eso, retocar el
 * layout obligaba a releer la lógica de red para saber si se estaba rompiendo
 * algo, y la única forma de probar una mutación era montar la pantalla entera.
 *
 * Es el reparto que ya siguen `mercado`, `ops` y `mi-pipeline`: el
 * comportamiento en `_hooks/`, la presentación en `_components/`.
 *
 * Refactor puro: mismas rutas, mismas claves de caché, mismo orden de efectos
 * y mismas invalidaciones que tenía `page.tsx`.
 */
"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "@/lib/toast";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm, type UseFormReturn } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import type * as z from "zod/mini";
import { nuevaRegla } from "@/lib/forms/esquemas";
import { apiMutate } from "@/lib/api-client";
import { primeraVez, registrarEvento } from "@/lib/analytics";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { watchlistKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";
import { organizacionResuelta } from "@/hooks/use-organization";
import { parsePrefill, prefillToFormState } from "./use-watchlist-rules";
import { RULES_KEY, useReglasDeLaOrganizacion } from "./use-reglas-de-la-organizacion";
import {
  type CriteriosDelPrefill,
  cuerpoDeNuevaRegla,
  ruidoAvisado,
  useCriteriosDelPrefill,
  usePreviewRegla,
} from "./use-preview-regla";
import { activeRulesOf } from "./watchlist-matches";
import { useResultadosCombinados } from "./use-resultados-combinados";
import { ccaaOptions } from "./watchlist-rule-options";
import type { ApiRule, CatalogosCodificados, MatchItem, RuleBody } from "./watchlist-rule-types";

export type WatchlistTab = "reglas" | "favoritos";


/**
 * Vuelta del enlace de baja del correo.
 *
 * El backend pausa las reglas y redirige aquí con `?baja=<n>`. Sin este aviso,
 * quien pulsa el enlace aterriza en una lista de reglas que se han apagado
 * solas y no hay nada en pantalla que lo explique.
 */
function useAvisoBajaCorreos(): void {
  const searchParams = useSearchParams();
  const router = useRouter();
  const bajaAvisada = useRef(false);

  useEffect(() => {
    const baja = searchParams.get("baja");
    if (baja === null || bajaAvisada.current) return;
    bajaAvisada.current = true;
    const pausadas = Number.parseInt(baja, 10);
    toast.info(
      Number.isFinite(pausadas) && pausadas > 0
        ? `Correos pausados: ${pausadas} regla(s) en pausa. Reactívalas desde aquí cuando quieras.`
        : "No había reglas activas que pausar.",
    );
    const params = new URLSearchParams(searchParams.toString());
    params.delete("baja");
    router.replace(params.size > 0 ? `?${params.toString()}` : "/mi-watchlist", {
      scroll: false,
    });
  }, [searchParams, router]);
}

/** Valores de «Nueva regla»: cinco claves de `WatchlistRuleBody` (S7.2). */
export type NuevaReglaValores = z.input<typeof nuevaRegla.esquema>;

const NUEVA_VACIA: NuevaReglaValores = {
  keyword: "",
  cpv: "",
  min_importe: "",
  ccaa: "",
  frequency: "daily",
};

/** El formulario «Nueva regla» (react-hook-form + esquema) y su envío. */
export interface NuevaReglaForm {
  form: UseFormReturn<NuevaReglaValores>;
  /** Valida, crea la regla y vacía el formulario. Sin palabra clave no crea nada. */
  submit: () => void;
  creating: boolean;
  /** F5.5 — valida y pide la vista previa de ruido de lo escrito. */
  probar: () => void;
  preview: ReturnType<typeof usePreviewRegla>;
  /** Lo que trajo el prefill sin campo en el alta rápida; se guarda con la regla. */
  criteriosDelPrefill: CriteriosDelPrefill;
  quitarCriteriosDelPrefill: () => void;
}

export interface MiWatchlistState {
  tab: WatchlistTab;
  setTab: (tab: WatchlistTab) => void;
  nueva: NuevaReglaForm;
  formOpen: boolean;
  setFormOpen: (open: boolean | ((previo: boolean) => boolean)) => void;
  ccaaList: string[];
  /** Catálogo de tecnologías para el criterio de S4.4; vacío si meta falla. */
  tecnologiaList: string[];
  /** Catálogos CODICE de `/meta/filters`; vacíos si meta falla. */
  catalogos: CatalogosCodificados;
  rules: ApiRule[] | undefined;
  ruleCount: number;
  rulesLoading: boolean;
  /**
   * Fallo al leer las reglas. La lista lo pinta en su sitio: sin él, una carga
   * fallida se leía como «No tienes reglas».
   */
  rulesError: unknown;
  refetchRules: () => void;
  activeRules: ApiRule[];
  editingRule: ApiRule | null;
  setEditingRule: (rule: ApiRule | null) => void;
  /** Guarda la edición y cierra el panel solo si el PUT fue bien. */
  saveEdit: (id: number, body: RuleBody) => void;
  savingEdit: boolean;
  updateRule: (id: number, body: RuleBody) => void;
  deleteRule: (id: number) => void;
  combined: MatchItem[] | undefined;
  matchesLoading: boolean;
  /** Fallaron todas las reglas: no hay nada que enseñar, y no es un vacío. */
  matchesError: unknown;
  /** Reglas activas que no respondieron cuando otras sí: la lista es parcial. */
  reglasSinRespuesta: number;
  refetchMatches: () => void;
}

export function useMiWatchlist(): MiWatchlistState {
  const qc = useQueryClient();
  const searchParams = useSearchParams();
  const [tab, setTab] = useState<WatchlistTab>("reglas");

  useAvisoBajaCorreos();

  // Prefill desde la command palette: "Crear regla de watchlist con estos
  // filtros" navega aquí con ?prefill=<filterParams JSON-encoded>. Se lee
  // una sola vez como estado inicial (no en un efecto) — el usuario puede
  // seguir editando el formulario libremente después.
  const prefilled = useMemo(
    () => prefillToFormState(parsePrefill(searchParams.get("prefill"))),
    [searchParams],
  );

  const nuevaForm = useForm<NuevaReglaValores>({
    resolver: zodResolver(nuevaRegla.esquema),
    defaultValues: {
      keyword: prefilled.keyword,
      cpv: prefilled.cpv,
      min_importe: prefilled.min_importe,
      ccaa: prefilled.ccaa,
      frequency: prefilled.frequency,
    },
  });
  // Se vacían al crear la regla: la siguiente que se escriba no los hereda.
  const [criteriosDelPrefill, vaciarCriteriosDelPrefill] = useCriteriosDelPrefill(prefilled);
  const [formOpen, setFormOpen] = useState(true);

  /* ---- Reglas (server-side), de la organización activa ---- */
  const { organizationId, reglas, enLaOrganizacion } = useReglasDeLaOrganizacion();
  // La edición recuerda en qué organización se abrió: cambiar de organización la
  // cierra, en vez de guardar la regla de un equipo en otro (404).
  const [edicion, setEdicion] = useState<{ rule: ApiRule; organizationId: typeof organizationId } | null>(null);
  const editingRule = edicion && edicion.organizationId === organizationId ? edicion.rule : null;
  const setEditingRule = (rule: ApiRule | null) => setEdicion(rule ? { rule, organizationId } : null);
  // `isPending` y no `isLoading`: en el servidor la organización no se sabe y la
  // consulta está retenida, e `isLoading` pintaba «sin reglas» donde el cliente
  // pintaba el esqueleto; React no hidrataba y lo escrito en el formulario se perdía.
  const { data: rules, isPending: rulesLoading, error: rulesError, refetch: refetchRulesQuery } = reglas;

  /* ---- Catálogos de filtros (best-effort desde meta) ---- */
  // Una sola consulta para CCAA y tecnología: `useMetaFilters` comparte la
  // clave de caché con el resto de la consola, así que pedir las dos
  // dimensiones no añade una petición (ver `hooks/use-meta-filters.ts`).
  const { data: meta } = useMetaFilters();
  const ccaaList = ccaaOptions(meta?.ccaa);
  const tecnologiaList = meta?.tecnologia ?? [];
  const catalogos = { procedimiento: meta?.procedimiento ?? [], tipo_contrato: meta?.tipo_contrato ?? [] };

  /* ---- Mutations ---- */
  const invalidate = () => qc.invalidateQueries({ queryKey: watchlistKeys.rules });

  const createMut = useMutation({
    meta: { errorTitle: "No se pudo crear la regla" },
    mutationFn: ({ body }: { body: RuleBody; ruido?: "si" | "no" }) =>
      apiMutate("POST", RULES_KEY, enLaOrganizacion(body)),
    onSuccess: (_respuesta, { ruido }) => {
      void invalidate();
      // Crear la primera regla de vigilancia es la señal de activación del
      // producto: es el momento en que alguien pasa de mirar el mercado a
      // pedirle al sistema que lo mire por él. `primeraVez` distingue esa
      // primera de las siguientes, que es lo que hace medible el embudo de
      // activación en vez de un contador de uso. Sin propiedades del contenido
      // de la regla: qué CPV o qué keyword vigila alguien no es una dimensión
      // de producto, es su estrategia comercial. F5.5: sí viaja si la vista
      // previa de esta misma regla avisó de ruido (`ruidoAvisado`).
      registrarEvento("regla_creada", {
        primera_vez: primeraVez("regla"),
        ...(ruido ? { ruido_avisado: ruido } : {}),
      });
    },
  });
  const updateMut = useMutation({
    meta: { errorTitle: "No se pudo guardar la regla" },
    mutationFn: ({ id, body }: { id: number; body: RuleBody }) =>
      apiMutate("PUT", `${RULES_KEY}/${id}`, enLaOrganizacion(body)),
    onSuccess: invalidate,
  });
  const deleteMut = useMutation({
    meta: { errorTitle: "No se pudo borrar la regla" },
    mutationFn: (id: number) => apiMutate("DELETE", conOrganizacion(`${RULES_KEY}/${id}`, organizationId)),
    onSuccess: invalidate,
  });

  // F5.5 — vista previa de ruido del alta rápida, con el mismo cuerpo que se
  // guardará (`cuerpoDeNuevaRegla`).
  const previewNueva = usePreviewRegla();
  const crear = (valores: NuevaReglaValores) => {
    // Sin la organización resuelta el alta iría a la personal: se espera.
    if (!organizacionResuelta(organizationId)) return;
    const body = cuerpoDeNuevaRegla(valores, criteriosDelPrefill);
    // Se vacía al guardar, no al pulsar: si el POST falla, lo escrito se queda.
    createMut.mutate(
      { body, ruido: ruidoAvisado(previewNueva, body) },
      {
        onSuccess: () => {
          nuevaForm.reset(NUEVA_VACIA);
          vaciarCriteriosDelPrefill();
          previewNueva.reset();
        },
      },
    );
  };
  // `handleSubmit` dentro del evento, no al renderizar (compilador de React).
  const submit = () => void nuevaForm.handleSubmit(crear)();
  const probarNueva = () =>
    void nuevaForm.handleSubmit((valores) =>
      previewNueva.mutate(cuerpoDeNuevaRegla(valores, criteriosDelPrefill)),
    )();

  const activeRules = useMemo(() => activeRulesOf(rules), [rules]);

  /* ---- Resultados combinados (matches reales por regla activa) ---- */
  const { data: matches, isLoading: matchesLoading, error: matchesError, refetch: refetchMatches } =
    useResultadosCombinados(activeRules, organizationId);
  const combined = matches?.items;

  return {
    tab,
    setTab,
    nueva: {
      form: nuevaForm,
      submit,
      // También mientras no se sabe la organización: el botón espera a ella.
      creating: createMut.isPending || !organizacionResuelta(organizationId),
      probar: probarNueva,
      preview: previewNueva,
      criteriosDelPrefill,
      quitarCriteriosDelPrefill: () => (vaciarCriteriosDelPrefill(), previewNueva.reset()),
    },
    formOpen,
    setFormOpen,
    ccaaList,
    tecnologiaList,
    catalogos,
    rules,
    ruleCount: rules?.length ?? 0,
    rulesLoading,
    rulesError,
    refetchRules: () => void refetchRulesQuery(),
    activeRules,
    editingRule,
    setEditingRule,
    saveEdit: (id, body) =>
      updateMut.mutate({ id, body }, { onSuccess: () => setEditingRule(null) }),
    savingEdit: updateMut.isPending,
    updateRule: (id, body) => updateMut.mutate({ id, body }),
    deleteRule: (id) => deleteMut.mutate(id),
    combined,
    matchesLoading,
    matchesError,
    reglasSinRespuesta: matches?.sinRespuesta ?? 0,
    refetchMatches: () => void refetchMatches(),
  };
}
