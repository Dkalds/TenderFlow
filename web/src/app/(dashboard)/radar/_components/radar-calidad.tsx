"use client";

/**
 * ¿Lo que el Radar pone arriba es lo que el equipo gana? (S3.2)
 *
 * Aquí no se calcula nada. La precisión, el denominador, el umbral y la
 * ventana llegan resueltos del backend, y la regla de ADR-014 —sin denominador
 * suficiente no se pinta un porcentaje— ya vive dentro de `RadarQualityNota` /
 * `RadarQualityResumen`. Esta pieza sólo decide **dónde** se dice y **qué
 * banda** encabeza: la Caliente, que es la que justifica el orden de la lista.
 *
 * Fue una franja encima de la lista. Está en el pie, junto a «las mejor
 * puntuadas», porque se consulta de vez en cuando y no en cada triaje; el
 * cuadro por banda es además un panel de Oportunidades › Rendimiento.
 *
 * Sin ninguna banda sellada no hay botón: un hueco es mejor que una frase
 * que no informa.
 */

import { RadarQualityNota, RadarQualityResumen } from "@/components/pursuits/radar-quality";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { usePursuitMetrics } from "@/hooks/use-pursuits";

export function RadarCalidad() {
  const { data } = usePursuitMetrics();

  const calidad = data?.radar_quality ?? null;
  const bandas = calidad?.bandas ?? [];
  if (!calidad || bandas.length === 0) return null;

  // Presencia, no cálculo: `RadarQualityNota` devuelve `null` si esa banda no
  // tiene oportunidades, y hay que saberlo para poner en su lugar la frase que
  // sí se sostiene.
  const hayCaliente = bandas.some((banda) => banda.banda === "Caliente");

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button type="button" variant="quiet" size="xs" className="flex-none">
          Acierto del Radar
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" side="top" aria-label="Acierto del Radar" className="w-[320px] p-3">
        {hayCaliente ? (
          <RadarQualityNota calidad={calidad} banda="Caliente" className="text-tf-meta" />
        ) : (
          <p className="text-tf-meta">
            Ninguna oportunidad abierta desde la banda Caliente ha llegado todavía a un cierre con veredicto.
          </p>
        )}
        <RadarQualityResumen calidad={calidad} className="border-divider mt-2.5 border-t pt-2.5" />
      </PopoverContent>
    </Popover>
  );
}
