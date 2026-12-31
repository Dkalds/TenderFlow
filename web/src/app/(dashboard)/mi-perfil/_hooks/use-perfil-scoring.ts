"use client";

/**
 * Perfil de scoring del usuario en el ámbito activo: carga, formulario,
 * guardado y borrado.
 *
 * El formulario es react-hook-form con el esquema de `UserProfileBody` (S7.2),
 * que parte de cada respuesta del servidor; `dirty` es lo que saca «Guardar».
 * Sin esa respuesta no hay formulario que enseñar: el PUT reemplaza el perfil
 * entero, y guardar encima de los valores por defecto lo borraría.
 */

import { useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm, useWatch, type UseFormReturn } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import type * as z from "zod/mini";
import { toast } from "@/lib/toast";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { primeraVez, registrarEvento } from "@/lib/analytics";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { perfilKeys, radarKeys } from "@/lib/query-keys";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { perfilFormulario } from "@/lib/forms/esquemas";
import { conPalabras, sinPalabras } from "../_lib/intereses";
import { DEFAULT_WEIGHTS, PENALIZACIONES, hydrateWeights, sonPesosGlobales, sumWeights } from "../_lib/pesos";

export type UserProfile = Schemas["UserProfileOut"];
export type CuerpoPerfil = Schemas["UserProfileBody"];

/** Valores del formulario: las claves editables de `UserProfileBody` (S7.2). */
export type PerfilValores = z.input<typeof perfilFormulario>;
type Campo = keyof PerfilValores;

export const PERFIL_VACIO: PerfilValores = {
  weights: { ...DEFAULT_WEIGHTS, ...PENALIZACIONES },
  afinidad_keywords: [],
  excluidas: [],
  cpvs: [],
  ccaa: [],
  importe_min: null,
  importe_max: null,
  visibility: "private",
};

/** Respuesta del servidor → valores del formulario. */
function valoresDe(data: UserProfile): PerfilValores {
  return {
    weights: hydrateWeights(data.weights),
    afinidad_keywords: data.afinidad_keywords ?? [],
    excluidas: data.excluidas ?? [],
    cpvs: data.cpvs ?? [],
    ccaa: data.ccaa ?? [],
    importe_min: data.importe_min ?? null,
    importe_max: data.importe_max ?? null,
    // Un perfil heredado es de otra persona: guardar crea uno propio, y ese
    // nace privado. Con el `organization` del heredado, quien solo quería
    // retocar sus pesos acababa compartiendo un segundo perfil con el equipo.
    visibility: data.visibility === "organization" && !data.inherited ? "organization" : "private",
  };
}

const oNada = <T>(lista: T[]) => (lista.length > 0 ? lista : null);

/**
 * El cuerpo que se guarda —y el que se previsualiza—: una lista vacía viaja
 * como `null` («sin preferencia») y los pesos, solo si cuadran y no son los
 * globales. Guardar una copia de los globales dejaba el perfil congelado en
 * ellos: con `null` el backend aplica los que haya en cada momento.
 */
export function cuerpoDePerfil(v: PerfilValores, organizationId: number | null | undefined): CuerpoPerfil {
  return {
    weights: sumWeights(v.weights) === 100 && !sonPesosGlobales(v.weights) ? v.weights : null,
    afinidad_keywords: oNada(v.afinidad_keywords),
    excluidas: oNada(v.excluidas),
    cpvs: oNada(v.cpvs),
    ccaa: oNada(v.ccaa),
    importe_min: v.importe_min,
    importe_max: v.importe_max,
    organization_id: organizationId ?? null,
    visibility: v.visibility,
  };
}

/** Los campos cambiados desde lo último que se cargó o se guardó. */
function sinGuardar(form: UseFormReturn<PerfilValores>): Partial<PerfilValores> {
  return Object.fromEntries(
    Object.entries(form.getValues()).filter(([campo]) => form.getFieldState(campo as Campo).isDirty),
  );
}

/**
 * Lo guardado pasa a ser `base`, con `cambios` encima. A mano y no con
 * `keepDirtyValues`, que conserva los valores pero da el formulario por limpio.
 */
function partirDe(form: UseFormReturn<PerfilValores>, base: PerfilValores, cambios: Partial<PerfilValores>) {
  form.reset(base);
  for (const [campo, valor] of Object.entries(cambios) as [Campo, never][]) {
    form.setValue(campo, valor, { shouldDirty: true });
  }
}

export function usePerfilScoring() {
  const queryClient = useQueryClient();
  const activeOrganizationId = useActiveOrganizationId();
  // Hay un perfil por organización: sin el parámetro, la API responde por la personal.
  const url = `/api/v1/me/profile${activeOrganizationId ? `?organization_id=${activeOrganizationId}` : ""}`;
  const clave = [...perfilKeys.me, activeOrganizationId];

  const { data, isPending, error, refetch } = useQuery<UserProfile>({
    queryKey: clave,
    queryFn: () => fetchWithAuth<UserProfile>(url),
    // El perfil de scoring es el de la organización activa: pedirlo antes de
    // saber cuál es trae el de la personal, y el formulario se rellenaría con
    // unos pesos que no son los que se están editando.
    enabled: organizacionResuelta(activeOrganizationId),
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });

  const form = useForm<PerfilValores>({ resolver: zodResolver(perfilFormulario), defaultValues: PERFIL_VACIO });
  const valores = useWatch({ control: form.control }) as PerfilValores;

  // De qué organización es lo que hay en el formulario.
  const cargada = useRef<number | null | undefined>(undefined);
  useEffect(() => {
    if (!data) return;
    // Lo que se esté cambiando sigue ahí cuando llega el mismo perfil otra vez: tras
    // guardar, al reintentar o al volver a la pestaña.
    const cambios = cargada.current === activeOrganizationId ? sinGuardar(form) : {};
    cargada.current = activeOrganizationId;
    partirDe(form, valoresDe(data), cambios);
  }, [data, form, activeOrganizationId]);

  /** Cambia unos campos marcándolos sucios; tras un intento de guardar, revalida. */
  function cambiar(cambios: Partial<PerfilValores>) {
    for (const [campo, valor] of Object.entries(cambios) as [Campo, never][]) {
      form.setValue(campo, valor, { shouldDirty: true, shouldValidate: form.formState.isSubmitted });
    }
  }

  // Por la fecha y no por sus campos: un perfil con todo a `null` (los pesos
  // globales y ningún interés) existe, tapa al de la organización y se borra.
  const hasProfile = data?.updated_at != null;
  /** El perfil que se ve es el compartido de otra persona, no uno propio. */
  const inherited = data?.inherited === true;

  /** Lo que deja viejo un perfil distinto: lo calculado con él y el Radar. */
  const refrescar = () => {
    void queryClient.invalidateQueries({ queryKey: perfilKeys.calculado });
    void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
  };

  const saveMut = useMutation({
    mutationFn: (v: PerfilValores) =>
      apiMutate<Schemas["StatusOk"]>("PUT", "/api/v1/me/profile", cuerpoDePerfil(v, activeOrganizationId)),
    onSuccess: (_ok, guardado) => {
      const antes = data && hasProfile && !inherited ? valoresDe(data) : null;
      // Lo que se haya cambiado mientras se guardaba sigue encima, y sin guardar.
      partirDe(form, guardado, form.getValues());
      refrescar();
      // Configuración inicial del perfil: hasta que existe, el Radar puntúa con
      // los pesos genéricos de `settings.SCORING_WEIGHTS` y el orden que ve el
      // usuario es el de otro. `primeraVez` separa esa configuración inicial de
      // los reajustes, que son uso normal. Sin propiedades del contenido: los
      // pesos, las palabras y los CPV son la estrategia comercial de quien los
      // pone, no una dimensión de producto.
      registrarEvento("perfil_configurado", { primera_vez: primeraVez("perfil") });
      toast.success(
        "Guardado. Tu Radar ya lo usa.",
        antes ? { action: { label: "Deshacer", onClick: () => guardarCon(antes) } } : undefined,
      );
      // La API contesta solo que sí: la fecha, y de quién es, llegan al volver a pedirlo.
      return queryClient.invalidateQueries({ queryKey: clave });
    },
    meta: { errorTitle: "No se pudo guardar el perfil" },
  });

  /** Rellena el formulario con otro perfil y lo guarda: el que se propone la primera vez, o el de antes. */
  function guardarCon(cambios: Partial<PerfilValores>) {
    cambiar(cambios);
    saveMut.mutate(form.getValues());
  }

  const deleteMut = useMutation({
    mutationFn: () => apiMutate("DELETE", url),
    onSuccess: () => {
      form.reset(PERFIL_VACIO);
      void queryClient.invalidateQueries({ queryKey: perfilKeys.me });
      void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
      toast.success("Perfil eliminado. El Radar ya no usa tus ajustes.");
    },
    meta: { errorTitle: "No se pudo eliminar el perfil" },
  });

  const { afinidad_keywords: palabras, excluidas, cpvs, ccaa, weights } = valores;
  // El backend rechaza una afinidad de 100 (ver `moverPeso`).
  const weightsValid = sumWeights(weights) === 100 && (weights.afinidad ?? 0) < 100;
  const validez = perfilFormulario.safeParse(valores);

  return {
    data,
    /** Falló la carga (sin `data`) o un refresco: lo que se ve puede no ser lo guardado. */
    errorDeCarga: error,
    reintentarCarga: () => void refetch(),
    // `isPending` y no `isLoading`: con la organización aún sin resolver la
    // consulta está retenida, y `isLoading` —que exige un fetch en vuelo— diría
    // que ya no se está cargando cuando todavía no hay nada que enseñar.
    isLoading: isPending,
    hasProfile,
    inherited,
    valores,
    organizationId: activeOrganizationId,
    weightsValid,
    /** Por qué no se puede guardar lo que hay en pantalla, si es el caso. */
    motivoBloqueo: error
      ? // Guardar reemplaza el perfil entero: sobre uno desactualizado desharía lo
        // último que se guardó, p. ej. los pesos de una propuesta recién aplicada.
        "Vuelve a cargar tu perfil para poder guardar."
      : !weightsValid
        ? "Los pesos deben sumar 100 para guardar."
        : (validez.error?.issues[0]?.message ?? null),
    cambiar,
    /** Añade palabras y CPV a lo que haces; una palabra no puede estar en las dos listas. */
    anadirIntereses: (nuevos: { palabras?: readonly string[]; cpvs?: readonly string[] }) =>
      cambiar({
        afinidad_keywords: conPalabras(palabras, nuevos.palabras ?? []),
        excluidas: sinPalabras(excluidas, nuevos.palabras ?? []),
        cpvs: [...new Set([...cpvs, ...(nuevos.cpvs ?? [])])],
      }),
    quitarPalabra: (palabra: string) => cambiar({ afinidad_keywords: sinPalabras(palabras, [palabra]) }),
    quitarCpv: (cpv: string) => cambiar({ cpvs: cpvs.filter((otro) => otro !== cpv) }),
    excluir: (nuevas: readonly string[]) =>
      cambiar({ excluidas: conPalabras(excluidas, nuevas), afinidad_keywords: sinPalabras(palabras, nuevas) }),
    volverAVer: (palabra: string) => cambiar({ excluidas: sinPalabras(excluidas, [palabra]) }),
    alternarCcaa: (nombre: string) =>
      cambiar({ ccaa: ccaa.includes(nombre) ? ccaa.filter((otra) => otra !== nombre) : [...ccaa, nombre] }),
    dirty: form.formState.isDirty,
    /** Valida con el esquema y guarda. */
    guardar: () => void form.handleSubmit((v) => saveMut.mutate(v))(),
    guardarCon,
    /** Vuelve a lo último que se cargó o se guardó. */
    descartar: () => form.reset(),
    saveMut,
    deleteMut,
  };
}

export type Perfil = ReturnType<typeof usePerfilScoring>;
