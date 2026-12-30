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
 */
"use client";

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { toast } from "@/lib/toast";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm, useWatch, type UseFormReturn } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import type * as z from "zod/mini";
import { nuevaRegla } from "@/lib/forms/esquemas";
import { importeDeTexto, rangoDelDerecho } from "@/lib/forms/valores";
import { apiMutate } from "@/lib/api-client";
import { primeraVez, registrarEvento } from "@/lib/analytics";
import { refrescarReglas } from "@/hooks/use-avisos";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { watchlistKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";
import { organizacionResuelta } from "@/hooks/use-organization";
import { useRadarDismissals } from "@/hooks/use-radar";
import { formStateToBody, parsePrefill, prefillToFormState, tieneCriterio } from "./use-watchlist-rules";
import { RULES_KEY, useReglasDeLaOrganizacion } from "./use-reglas-de-la-organizacion";
import {
  type CriteriosDelPrefill,
  reglaDelAlta,
  ruidoAvisado,
  useCriteriosDelPrefill,
  usePreviewRegla,
} from "./use-preview-regla";
import { activeRulesOf, type ResultadoCombinado } from "./watchlist-matches";
import { useResultadosCombinados } from "./use-resultados-combinados";
import { type WatchlistTab, useAvisoBajaCorreos, usePestana } from "./use-url-watchlist";
import { ccaaOptions } from "./watchlist-rule-options";
import type { ApiRule, CatalogosCodificados, RuleBody } from "./watchlist-rule-types";

/** Valores de «Nueva regla»: seis claves de `WatchlistRuleBody` (S7.2). */
export type NuevaReglaValores = z.input<typeof nuevaRegla.esquema>;

const NUEVA_VACIA: NuevaReglaValores = {
  keyword: "",
  tecnologia: "",
  cpv: "",
  min_importe: "",
  ccaa: "",
  frequency: "daily",
};

/** El formulario «Nueva regla» (react-hook-form + esquema) y su envío. */
export interface NuevaReglaForm {
  form: UseFormReturn<NuevaReglaValores>;
  /** Valida, crea la regla y vacía el formulario. Sin ningún criterio no crea nada. */
  submit: () => void;
  creating: boolean;
  /** F5.5 — valida y pide la vista previa de ruido de lo escrito. */
  probar: () => void;
  preview: ReturnType<typeof usePreviewRegla>;
  /** Lo que trajo el prefill sin campo en el alta rápida; se guarda con la regla. */
  criteriosDelPrefill: CriteriosDelPrefill;
  quitarCriteriosDelPrefill: () => void;
  /** La provincia del prefill que una regla no puede guardar, para decirlo. */
  provinciaSinGuardar: string;
}

export interface MiWatchlistState {
  tab: WatchlistTab;
  setTab: (tab: WatchlistTab) => void;
  nueva: NuevaReglaForm;
  formOpen: boolean;
  setFormOpen: (open: boolean) => void;
  ccaaList: string[];
  /** Catálogo de tecnologías para el criterio de S4.4; vacío si meta falla. */
  tecnologiaList: string[];
  /** Catálogos CODICE de `/meta/filters`; vacíos si meta falla. */
  catalogos: CatalogosCodificados;
  rules: ApiRule[] | undefined;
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
  /** Lo que traen las reglas activas, sin lo descartado. */
  combined: ResultadoCombinado[] | undefined;
  /** Cuántos resultados no se enseñan porque ya se descartaron. */
  descartadas: number;
  matchesLoading: boolean;
  /** Fallaron todas las reglas: no hay nada que enseñar, y no es un vacío. */
  matchesError: unknown;
  /** Reglas activas que no respondieron cuando otras sí: la lista es parcial. */
  reglasSinRespuesta: number;
  resultadosRecortados: boolean;
  refetchMatches: () => void;
}

export function useMiWatchlist(): MiWatchlistState {
  const qc = useQueryClient();
  const searchParams = useSearchParams();
  const [tab, setTab] = usePestana();

  useAvisoBajaCorreos();

  // Prefill desde la command palette: "Crear regla de watchlist con estos
  // filtros" navega aquí con ?prefill=<filterParams JSON-encoded>. Se lee
  // una sola vez como estado inicial (no en un efecto) — el usuario puede
  // seguir editando el formulario libremente después.
  const prefill = searchParams.get("prefill");
  const prefilled = useMemo(() => prefillToFormState(parsePrefill(prefill)), [prefill]);

  const nuevaForm = useForm<NuevaReglaValores>({
    resolver: zodResolver(nuevaRegla.esquema),
    defaultValues: {
      keyword: prefilled.keyword,
      tecnologia: prefilled.tecnologia,
      cpv: prefilled.cpv,
      min_importe: prefilled.min_importe,
      ccaa: prefilled.ccaa,
      frequency: prefilled.frequency,
    },
  });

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
  const activeRules = useMemo(() => activeRulesOf(rules), [rules]);

  // Plegado mientras la persona no diga otra cosa, salvo que no tenga reglas o
  // venga con una a medio escribir: con reglas, lo primero son sus resultados.
  const [formElegido, setFormOpen] = useState<boolean | null>(prefill ? true : null);
  const formOpen = formElegido ?? rules?.length === 0;

  /* ---- Catálogos de filtros (best-effort desde meta) ---- */
  // Una sola consulta para CCAA y tecnología: `useMetaFilters` comparte la
  // clave de caché con el resto de la consola, así que pedir las dos
  // dimensiones no añade una petición (ver `hooks/use-meta-filters.ts`).
  const { data: meta } = useMetaFilters();
  const ccaaList = ccaaOptions(meta?.ccaa);
  const tecnologiaList = meta?.tecnologia ?? [];
  const catalogos = {
    procedimiento: meta?.procedimiento ?? [],
    tipo_contrato: meta?.tipo_contrato ?? [],
    provincia: meta?.provincia ?? [],
  };
  // Se vacían al crear la regla: la siguiente que se escriba no los hereda.
  const ccaa = useWatch({ control: nuevaForm.control, name: "ccaa" });
  const delPrefill = useCriteriosDelPrefill(prefilled, catalogos.provincia, ccaa);

  /* ---- Mutations ---- */
  const invalidate = () => refrescarReglas(qc);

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
    onSuccess: () => {
      // La clave de los resultados son los ids de las reglas, que no cambian al
      // editar un criterio. Crear y borrar sí la cambian: invalidarlos allí
      // volvía a pedir la regla recién borrada, y su 404 salía como fallo.
      void qc.invalidateQueries({ queryKey: watchlistKeys.combinados });
      return invalidate();
    },
  });
  const deleteMut = useMutation({
    meta: { errorTitle: "No se pudo borrar la regla" },
    mutationFn: (id: number) => apiMutate("DELETE", conOrganizacion(`${RULES_KEY}/${id}`, organizationId)),
    onSuccess: invalidate,
  });

  // F5.5 — vista previa de ruido del alta rápida, con el mismo cuerpo que se
  // guardará (`reglaDelAlta`).
  const previewNueva = usePreviewRegla(organizationId);
  /** Valida y entrega el cuerpo; una regla sin criterios avisaría de todo el mercado. */
  const conCuerpo = (usar: (body: RuleBody) => void) =>
    void nuevaForm.handleSubmit((valores) => {
      const regla = reglaDelAlta(valores, delPrefill.criterios);
      if (!tieneCriterio(regla))
        nuevaForm.setError("keyword", { message: "Escribe una palabra clave o elige otro criterio." });
      // El máximo llega en el prefill, sin campo propio: se avisa en el mínimo.
      else if (!rangoDelDerecho(importeDeTexto(regla.min_importe), importeDeTexto(regla.max_importe)))
        nuevaForm.setError("min_importe", { message: "El mínimo no puede ser mayor que el máximo." });
      else usar(formStateToBody(regla, true));
    })();
  const crear = (body: RuleBody) => {
    // Sin la organización resuelta el alta iría a la personal: se espera.
    if (!organizacionResuelta(organizationId)) return;
    // Se vacía al guardar, no al pulsar: si el POST falla, lo escrito se queda.
    createMut.mutate(
      { body, ruido: ruidoAvisado(previewNueva, body) },
      {
        onSuccess: () => {
          nuevaForm.reset(NUEVA_VACIA);
          delPrefill.vaciar();
          previewNueva.reset();
          // Sigue abierto aunque ya haya reglas: plegarlo se llevaría el foco.
          setFormOpen(true);
          toast.success("Regla creada");
        },
      },
    );
  };

  /* ---- Resultados de tus reglas (matches reales por regla activa) ---- */
  const consulta = useResultadosCombinados(activeRules, organizationId);
  const resultados = consulta.data;
  // Lo descartado —aquí, en el Radar o en la Agenda: es el mismo triaje— no
  // vuelve a salir. Si no se sabe qué hay descartado, se enseña todo.
  const { data: idsDescartados } = useRadarDismissals();
  const combined = useMemo(() => {
    const fuera = new Set(idsDescartados);
    return resultados?.items.filter((item) => !fuera.has(item.id_externo));
  }, [resultados, idsDescartados]);

  return {
    tab,
    setTab,
    nueva: {
      form: nuevaForm,
      // `handleSubmit` dentro del evento, no al renderizar (compilador de React).
      submit: () => conCuerpo(crear),
      // También mientras no se sabe la organización: el botón espera a ella.
      creating: createMut.isPending || !organizacionResuelta(organizationId),
      probar: () => organizacionResuelta(organizationId) && conCuerpo((body) => previewNueva.mutate(body)),
      preview: previewNueva,
      criteriosDelPrefill: delPrefill.criterios,
      quitarCriteriosDelPrefill: () => (delPrefill.vaciar(), previewNueva.reset()),
      provinciaSinGuardar: delPrefill.provinciaSinGuardar,
    },
    formOpen,
    setFormOpen,
    ccaaList,
    tecnologiaList,
    catalogos,
    rules,
    rulesLoading,
    rulesError,
    refetchRules: () => void refetchRulesQuery(),
    activeRules,
    editingRule,
    setEditingRule,
    saveEdit: (id, body) => updateMut.mutate({ id, body }, { onSuccess: () => setEditingRule(null) }),
    savingEdit: updateMut.isPending,
    updateRule: (id, body) => updateMut.mutate({ id, body }),
    deleteRule: (id) => deleteMut.mutate(id),
    combined,
    descartadas: (resultados?.items.length ?? 0) - (combined?.length ?? 0),
    // Mientras no se saben las reglas tampoco se sabe si habrá resultados.
    matchesLoading: rulesLoading || consulta.isLoading,
    matchesError: consulta.error,
    reglasSinRespuesta: resultados?.sinRespuesta ?? 0,
    resultadosRecortados: resultados?.recortada ?? false,
    refetchMatches: () => void consulta.refetch(),
  };
}
