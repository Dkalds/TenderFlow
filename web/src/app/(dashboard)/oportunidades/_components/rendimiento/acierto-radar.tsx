/**
 * ¿Lo que el Radar puso arriba es lo que el equipo ganó? Un punto por
 * oportunidad resuelta de cada banda, lleno si se ganó. Con puntos no hace falta
 * muestra mínima: no se afirma ningún porcentaje, se ven los casos. El acierto,
 * con su mínimo, está en la tabla.
 */
import { BarraPct } from "@/components/console/dibujos";
import { Panel, PanelTitle } from "@/components/console/panel";
import { type RadarQuality, RadarQualityTabla, SinBandaSellada } from "@/components/pursuits/radar-quality";
import { cn, formatNumber } from "@/lib/utils";
import { RESUMEN_DETALLE } from "./valor-ponderado";

/** Más puntos que estos ya no se cuentan de un vistazo: pasan a barra. */
const TOPE_PUNTOS = 24;

export function AciertoRadar({ calidad, className }: { calidad: RadarQuality | null | undefined; className?: string }) {
  if (!calidad?.bandas?.length) {
    return (
      <Panel className={className}>
        <PanelTitle title="¿Acierta el Radar?" />
        <SinBandaSellada />
      </Panel>
    );
  }
  return (
    <Panel className={className}>
      <PanelTitle title="¿Acierta el Radar?" />
      <ul aria-label="Ganadas de cada banda del Radar" className="space-y-4">
        {calidad.bandas.map(({ banda, ganadas, resueltas }) => (
          <li key={banda}>
            <p className="text-tf-body flex justify-between gap-3 font-medium">
              {banda}
              <span className="tf-tnum text-muted-foreground">
                {resueltas ? `${formatNumber(ganadas)} de ${formatNumber(resueltas)}` : "Nada resuelto"}
              </span>
            </p>
            {resueltas > TOPE_PUNTOS ? (
              <BarraPct pct={(ganadas / resueltas) * 100} className="mt-1.5 h-3" />
            ) : resueltas ? (
              <span aria-hidden="true" className="mt-1.5 flex flex-wrap gap-1.5">
                {Array.from({ length: resueltas }, (_, i) => (
                  <span
                    key={i}
                    className={cn(
                      "size-4.5 rounded-full border-2",
                      i < ganadas ? "border-primary bg-primary" : "border-primary-ramp-3",
                    )}
                  />
                ))}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      <details className="mt-4">
        <summary className={RESUMEN_DETALLE}>Cifras por banda</summary>
        <div className="mt-3">
          <RadarQualityTabla calidad={calidad} />
        </div>
      </details>
    </Panel>
  );
}
