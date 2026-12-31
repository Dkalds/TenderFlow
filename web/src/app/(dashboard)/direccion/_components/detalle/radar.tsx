/**
 * ¿Acierta el Radar? La parte ganada de cada banda: si ordena bien, baja de
 * Caliente a Descarte. Si baja o no lo dice el backend (`radar_ordena_bien`).
 *
 * Es una cohorte —lo que se **abrió** desde cada banda en el periodo y cómo
 * acabó—, no una ventana de cierres como las otras capas.
 */
import Link from "next/link";

import {
  CoberturaRadar,
  SinBandaSellada,
  type RadarBandaCalidad,
  type RadarQuality,
} from "@/components/pursuits/radar-quality";
import type { Schemas } from "@/lib/api-types";
import { medidas } from "@/lib/medidas";
import { formatNumber } from "@/lib/utils";
import { AjustesSugeridos } from "../ajustes-sugeridos";
import { ENLACE_CAPA } from "./capa";

type Cuadro = Schemas["CuadroDireccion"];

export function RadarLateral({ recomendaciones = [] }: { recomendaciones?: string[] }) {
  return (
    <>
      <p className="text-tf-body">La nota que les puso el Radar al abrirlas, contra lo que pasó después.</p>
      <Link href="/oportunidades?vista=rendimiento" className={ENLACE_CAPA}>
        Ver el embudo en Oportunidades
      </Link>
      {recomendaciones.length > 0 ? (
        <div className="text-tf-body">
          <h3 className="font-semibold">Para ajustar</h3>
          <AjustesSugeridos recomendaciones={recomendaciones} />
        </div>
      ) : null}
    </>
  );
}

export function Radar({ cuadro }: { cuadro: Cuadro }) {
  const calidad = cuadro.radar_quality;
  const bandas = calidad?.bandas ?? [];
  return (
    // En tinta entera: el gris de estas notas no llega a 4,5:1 sobre este verde.
    <div className="[&_p]:text-foreground">
      {calidad && bandas.length > 0 ? <Bandas calidad={calidad} bandas={bandas} /> : <SinBandaSellada />}
    </div>
  );
}

function Bandas({ calidad, bandas }: { calidad: RadarQuality; bandas: RadarBandaCalidad[] }) {
  return (
    <>
      <ul aria-label="Cuánto se gana de cada banda" className="flex gap-1">
        {bandas.map((banda) => {
          const faltan = calidad.minimo_por_banda - banda.resueltas;
          return (
            <li key={banda.banda} className="flex min-w-0 flex-1 flex-col">
              <span className="max-md:text-tf-body order-last mt-2.5 truncate font-semibold">{banda.banda}</span>
              <span className="flex h-60 flex-col justify-end md:h-72">
                {banda.precision != null ? (
                  <>
                    <span className="font-display tf-tnum mb-1.5">
                      <strong className="text-tf-display md:text-tf-hero font-semibold">
                        {formatNumber(banda.ganadas)}
                      </strong>{" "}
                      de {formatNumber(banda.resueltas)}
                    </span>
                    <span
                      aria-hidden="true"
                      className="bg-foreground rounded-tl-md border-t-3 border-transparent"
                      ref={medidas({ height: `${banda.precision * 80}%` })}
                    />
                  </>
                ) : (
                  <span className="text-tf-body border-foreground border-t-3 border-b-0 border-dashed pt-2">
                    {banda.resueltas === 1 ? "1 cierre" : `${formatNumber(banda.resueltas)} cierres`}. Con{" "}
                    {formatNumber(faltan)} más se sabrá.
                  </span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      <CoberturaRadar calidad={calidad} />
    </>
  );
}
