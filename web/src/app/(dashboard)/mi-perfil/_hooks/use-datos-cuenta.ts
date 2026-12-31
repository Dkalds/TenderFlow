/**
 * Los dos derechos GDPR de Mi perfil › Mi cuenta: exportar (`GET /me/data`)
 * y borrar la cuenta (`DELETE /me`).
 *
 * Sin aviso global (`META_ERROR_EN_LINEA`): la vista enseña el fallo junto al
 * botón, con su arreglo cuando lo tiene, y el global lo repetiría. Tampoco hay
 * caché que invalidar: el export no cambia nada y el borrado termina en una
 * recarga completa hacia /login.
 */
"use client";

import { onlineManager, useMutation } from "@tanstack/react-query";
import { apiMutate, fetchBlobWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export function useExportarMisDatos() {
  return useMutation({
    // El endpoint devuelve un ZIP, no JSON: `fetchBlobWithAuth` es la
    // variante de `fetchWithAuth` que no parsea la respuesta, pero conserva
    // la redirección a /login en 401 y el `ApiError` con el `detail` RFC-7807.
    mutationFn: () => fetchBlobWithAuth("/api/v1/me/data"),
    meta: META_ERROR_EN_LINEA,
  });
}

export function useEliminarMiCuenta() {
  return useMutation({
    // Dos motivos por los que este botón devolvía 403/422 y nunca borró nada:
    //   1. `DELETE /me` cuelga de `require_recent_session` → `require_any_auth`,
    //      que rechaza toda mutación por cookie sin `X-CSRF-Token`
    //      (`api/routes/dual_auth.py`). El `fetch` crudo no lo adjuntaba;
    //      `apiMutate` sí.
    //   2. El endpoint exige cuerpo `{"confirmation": "DELETE"}`
    //      (`DeleteMyDataRequest`, `api/routes/me.py`). Se enviaba vacío.
    mutationFn: async () => {
      // La API revoca la sesión antes de esperar al almacén de ficheros. Desde
      // ahí, cualquier consulta de fondo (la campana) daría 401 y saltaría a
      // /login sin dejar leer qué quedó por borrar: React Query se queda en pausa
      // hasta la recarga que cierra el flujo, o hasta que el borrado se rechace.
      onlineManager.setOnline(false);
      try {
        return await apiMutate<Schemas["CuentaEliminada"]>("DELETE", "/api/v1/me", { confirmation: "DELETE" });
      } catch (error) {
        onlineManager.setOnline(true);
        throw error;
      }
    },
    meta: META_ERROR_EN_LINEA,
  });
}
