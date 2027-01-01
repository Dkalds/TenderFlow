/**
 * Saved views — persist and restore named filter combinations.
 *
 * A "view" is a snapshot of the global filter state (the nuqs-backed
 * `FiltersState`). Snapshots are stored server-side per user via
 * `/api/v1/saved-filters` and restored by replaying the setters.
 *
 * Mutations rely on the global toast feedback wired in `providers.tsx`
 * (see `query-feedback.ts`) through the `meta` field.
 */
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { primeraVez, registrarEvento } from "@/lib/analytics";
import type { FilterValues, FiltersState } from "@/lib/filters";
import { toast } from "@/lib/toast";

export type SavedView = Schemas["SavedFilter"];

const SAVED_VIEWS_KEY = ["saved-views"] as const;

/** Serialize the relevant filter fields into a JSON snapshot string. */
export function snapshotFilters(values: FilterValues): string {
  return JSON.stringify({
    q: values.q,
    rango: values.rango,
    estados: values.estados,
    ccaas: values.ccaas,
    tecnologias: values.tecnologias,
    importeMin: values.importeMin,
    soloAbiertas: values.soloAbiertas,
    // F1.1 — sólo si están puestos: una vista sin ellos se guarda igual que
    // antes de que existieran.
    ...(values.procedimientos?.length ? { procedimientos: values.procedimientos } : {}),
    ...(values.provincias?.length ? { provincias: values.provincias } : {}),
    ...(values.importeMax != null ? { importeMax: values.importeMax } : {}),
  });
}

/** Apply a saved JSON snapshot back onto the live filter state. */
export function applySnapshot(filters: FiltersState, filtersJson: string): void {
  let snap: Partial<FilterValues>;
  try {
    snap = JSON.parse(filtersJson) as Partial<FilterValues>;
  } catch {
    return;
  }
  filters.setQ(snap.q ?? "");
  filters.setRango(snap.rango ?? { desde: null, hasta: null });
  filters.setEstados(snap.estados ?? []);
  filters.setCcaas(snap.ccaas ?? []);
  filters.setTecnologias(snap.tecnologias ?? []);
  // `?? false` y no `?? filters.soloAbiertas`: una vista guardada antes de que
  // este filtro existiera describe un ámbito sin él, así que restaurarla tiene
  // que apagarlo. Dejarlo como estaba haría que la vista dependiera de lo que
  // hubiera activo al aplicarla — el mismo valor daría dos resultados.
  filters.setSoloAbiertas(snap.soloAbiertas ?? false);
  filters.setImporteMin(snap.importeMin ?? null);
  // Mismo criterio que `soloAbiertas`: una vista sin estos campos los apaga.
  filters.setProcedimientos(snap.procedimientos ?? []);
  filters.setProvincias(snap.provincias ?? []);
  filters.setImporteMax(snap.importeMax ?? null);
}

export function useSavedViews() {
  return useQuery({
    queryKey: SAVED_VIEWS_KEY,
    queryFn: () => fetchWithAuth<{ items: SavedView[] }>("/api/v1/saved-filters").then((r) => r.items),
    meta: { silent: true },
  });
}

export function useSaveView() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { name: string; filters_json: string }) => apiMutate("POST", "/api/v1/saved-filters", vars),
    meta: {
      successMessage: "Vista guardada",
      errorTitle: "No se pudo guardar la vista",
    },
    onSuccess: () => {
      // Señal de activación: guardar un criterio es el momento en que una
      // búsqueda deja de repetirse a mano. Va en `onSuccess` y no al pulsar,
      // por lo mismo que `export_lanzado`: un intento fallido no es uso.
      registrarEvento("vista_guardada", { primera_vez: primeraVez("vista") });
      return qc.invalidateQueries({ queryKey: SAVED_VIEWS_KEY });
    },
  });
}

/** Elimina una vista al momento y ofrece deshacerlo: la vuelve a guardar tal como estaba. */
export function useDeleteView() {
  const qc = useQueryClient();
  const refrescar = () => qc.invalidateQueries({ queryKey: SAVED_VIEWS_KEY });
  const recuperar = useMutation({
    mutationFn: ({ name, filters_json, visibility, organization_id }: SavedView) =>
      apiMutate("POST", "/api/v1/saved-filters", { name, filters_json, visibility, organization_id }),
    meta: { successMessage: "Vista recuperada", errorTitle: "No se pudo recuperar la vista" },
    onSuccess: refrescar,
  });
  return useMutation({
    mutationFn: ({ id }: SavedView) => apiMutate("DELETE", `/api/v1/saved-filters/${id}`),
    meta: { errorTitle: "No se pudo eliminar la vista" },
    onSuccess: (_, vista) => {
      toast("Vista eliminada", {
        description: vista.name,
        action: { label: "Deshacer", onClick: () => recuperar.mutate(vista) },
      });
      return refrescar();
    },
  });
}
