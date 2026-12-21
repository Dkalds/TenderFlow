"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { apiMutate, fetchBlobWithAuth } from "@/lib/api-client";
import type { GuionCriterio, GuionOferta, PuntoGuion } from "@/lib/api-types";
import { registrarEvento, tramoDeCriterios } from "@/lib/analytics";
import { guionKeys } from "@/lib/query-keys";

export type { GuionCriterio, GuionOferta, PuntoGuion };

/**
 * F2.6 — guion de la oferta técnica por criterio (D33: esquema, no prosa).
 *
 * La API lo expone como `POST` porque **genera**: cuesta una llamada al LLM y
 * consume presupuesto de la organización. Por eso aquí no hay `useQuery` que
 * lo pida al montar —abrir la pestaña Pliegos tres veces serían tres llamadas— sino
 * una mutación que se lanza con un botón y deja el resultado en la caché.
 *
 * La lectura (`guion`) sólo mira esa caché: nunca pide nada por su cuenta. El
 * backend ya cachea por firma de ficha y documentos, así que regenerar sin que
 * haya cambiado el pliego devuelve el mismo guion sin coste.
 */
export function useGuionOferta(licitacionId: string) {
  const queryClient = useQueryClient();
  // El guion gasta del tope diario de la organización activa (C2.9).
  const organizationId = useActiveOrganizationId();

  const guion = useQuery<GuionOferta>({
    // Con la organización: el guion es del pliego, pero las citas de documentos
    // propios que lo acompañan son de quien lo pidió.
    queryKey: [...guionKeys.detail(licitacionId), organizationId],
    // Nunca se ejecuta (`enabled: false`); existe porque `useQuery` exige una.
    queryFn: () => Promise.reject(new Error("El guion sólo se genera a petición")),
    enabled: false,
    staleTime: Infinity,
  });

  const generar = useMutation({
    mutationFn: () =>
      apiMutate<GuionOferta>(
        "POST",
        organizationId != null
          ? `/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/guion?organization_id=${organizationId}`
          : `/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/guion`,
      ),
    onSuccess: (resultado) => {
      queryClient.setQueryData([...guionKeys.detail(licitacionId), organizationId], resultado);
      // Sólo cuenta como generado un guion con contenido: `sin_guion` es el
      // pliego diciendo que no hay criterios, no uso de la herramienta.
      const criterios = resultado.criterios ?? [];
      if (criterios.length > 0) {
        registrarEvento("guion_generado", { criterios: tramoDeCriterios(criterios.length) });
      }
    },
    // El fallo lo dice el panel del guion, con el motivo del 429 si lo hay.
    meta: { silent: true },
  });

  // El fichero lleva las citas propias de la misma organización que pidió el guion.
  const obtenerFichero = (fichero: FicheroGuion) => {
    const ruta = `/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/${fichero}`;
    return fetchBlobWithAuth(organizationId != null ? `${ruta}?organization_id=${organizationId}` : ruta);
  };

  return { guion: guion.data ?? null, generar, obtenerFichero };
}

/** Lo que la API compone a partir del guion ya generado, sin volver a llamar al LLM. */
export type FicheroGuion = "guion.pdf" | "memoria.docx";

/**
 * El guion en Markdown, para descargar.
 *
 * Es formato, no contenido: cada línea sale de un campo de la respuesta, con
 * la misma forma que `services/rag/guion_oferta.py::a_markdown` —la cita como
 * referencia a documento y página, no como el texto citado—. `nombreDoc`
 * resuelve el id del documento a su nombre de fichero cuando se conoce. Las
 * citas de documentos propios (ADR-040) sí llevan el extracto, en un bloque
 * «De tus documentos» por criterio.
 */
export function guionAMarkdown(
  guion: GuionOferta,
  nombreDoc: (documentoId: number) => string = (id) => `doc ${id}`,
): string {
  const lineas = [`# Guion de la oferta técnica — ${guion.licitacion_id}`, ""];
  if (guion.sin_guion) {
    lineas.push(`_${guion.sin_guion}_`);
    return lineas.join("\n");
  }
  if (guion.citas_organizacion_fallidas) {
    // Un fallo de la búsqueda no es «no había nada»: lo mismo que dice la pantalla.
    lineas.push(
      "_No se pudieron consultar los documentos de tu organización: este guion sale sin sus citas._",
      "",
    );
  }
  for (const criterio of guion.criterios ?? []) {
    const peso = criterio.peso_pct != null ? ` (${criterio.peso_pct} puntos)` : "";
    lineas.push(`## ${criterio.criterio}${peso}`, "");
    for (const punto of criterio.puntos ?? []) {
      const refs = (punto.evidencia ?? [])
        .map((cita) => `${nombreDoc(cita.documento_id)} p. ${cita.page_number}`)
        .join(", ");
      const marca = punto.sin_base ? " _[sin base en el pliego]_" : refs ? ` _(${refs})_` : "";
      lineas.push(`- ${punto.texto}${marca}`);
    }
    lineas.push("");
    const propias = criterio.citas_organizacion ?? [];
    if (propias.length > 0) {
      lineas.push("### De tus documentos", "");
      for (const cita of propias) {
        const origen = cita.page_number != null ? `${cita.filename} p. ${cita.page_number}` : cita.filename;
        lineas.push(`- «${cita.cita}» _(${origen})_`);
      }
      lineas.push("");
    }
  }
  return lineas.join("\n");
}
