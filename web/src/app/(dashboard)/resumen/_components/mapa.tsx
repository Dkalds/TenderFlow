"use client";

import { useId, useState, type PointerEvent } from "react";
import { cn } from "@/lib/utils";
import { diaCercano } from "../_lib/carta";
import type { Plano, Tramo } from "../_lib/plano";
import type { Seleccion } from "../_lib/titular";
import { enPuntos, franja, trazo } from "../_lib/trazos";
import { CuentaAtras, RotuloHoy, RotulosDeDia, RotuloTramo } from "./mapa-rotulos";
import { Marca } from "./marca";

export type Filtro = "todo" | "tuyas" | "parati";

/** Hasta dónde se acierta un punto: el ratón apunta y el dedo tapa. */
const RADIO_RATON = 16;
const RADIO_DEDO = 34;
const DESVANECE = "transition-opacity duration-200";

/** Lo que va encima de la costa: los puntos de cada día y un nombre para las licitaciones que importan. */
export function Mapa({
  plano,
  tramo,
  descripcion,
  filtro,
  seleccion,
  onSeleccionar,
}: {
  plano: Plano;
  tramo: Tramo | null;
  descripcion: string;
  filtro: Filtro;
  seleccion: Seleccion | null;
  onSeleccionar: (seleccion: Seleccion) => void;
}) {
  const idDescripcion = useId();
  const [encima, setEncima] = useState<number | null>(null);
  const { curvas, ex, ey, cada } = plano;

  const todo = filtro === "todo";
  const dia = seleccion?.tipo === "dia" ? seleccion.dia : null;
  const enTramo = (d: number) => tramo != null && d >= tramo.de && d <= tramo.a;
  // Con todo el mercado los puntos se aprietan: encogen para no hacerse una raya.
  const talla = Math.min(6, cada * 0.55);
  const tallaTramo = Math.min(11, cada * 0.72);
  const curvaElegida = dia ? curvas[dia] : undefined;

  const diaBajo = (e: PointerEvent<SVGSVGElement>) => {
    if (!todo || (e.target as Element).closest("[role=button]")) return null;
    const { left, top } = e.currentTarget.getBoundingClientRect();
    const radio = e.pointerType === "mouse" ? RADIO_RATON : RADIO_DEDO;
    return diaCercano(plano.puntos, e.clientX - left, e.clientY - top, radio);
  };

  return (
    <>
      <p id={idDescripcion} className="sr-only">
        {descripcion}
      </p>
      <svg
        role="group"
        aria-label="Carta de cierres"
        aria-describedby={idDescripcion}
        className={cn("absolute inset-0 size-full select-none", encima != null && "cursor-pointer")}
        onPointerMove={(e) => setEncima(e.pointerType === "mouse" ? diaBajo(e) : null)}
        onPointerLeave={() => setEncima(null)}
        // `up` y no `down`: al arrastrar para desplazar la página llega `cancel`.
        onPointerUp={(e) => {
          const cercano = diaBajo(e);
          if (cercano != null) onSeleccionar({ tipo: "dia", dia: cercano });
        }}
      >
        {tramo && tramo.a > tramo.de && (
          <path
            d={franja(curvas[tramo.de], curvas[tramo.a], ex, ey)}
            opacity={todo ? 0.12 : 0.04}
            className={cn("fill-primary", DESVANECE)}
          />
        )}
        {curvaElegida && (
          <path d={trazo(curvaElegida, ex, ey)} strokeWidth={2} className="stroke-foreground fill-none" />
        )}

        <g aria-hidden="true" strokeLinecap="round" opacity={todo ? 1 : 0.25} className={DESVANECE}>
          {[...plano.puntos].map(([d, xy]) => {
            const elegido = d === dia || d === encima || (seleccion?.tipo === "tramo" && enTramo(d));
            const trazos = enPuntos(xy);
            const grueso = d === 0 ? 10 : (enTramo(d) ? tallaTramo : talla) + (elegido ? 1.5 : 0);
            return (
              <g key={d}>
                {d === 0 && <path d={trazos} strokeWidth={grueso + 5} className="stroke-rail" />}
                <path
                  d={trazos}
                  strokeWidth={grueso}
                  // Los primeros días van sobre el agua clara de la orilla: a medio tono no se verían.
                  strokeOpacity={elegido || d <= 3 || enTramo(d) ? 1 : 0.62}
                  className={d === 0 ? "stroke-sol" : elegido ? "stroke-foreground" : "stroke-orilla"}
                />
              </g>
            );
          })}
        </g>

        <RotulosDeDia rotulos={plano.rotulosDia} />
        {plano.cuentaAtras && <CuentaAtras {...plano.cuentaAtras} />}
        {plano.rotuloHoy && (
          <RotuloHoy
            rotulo={plano.rotuloHoy}
            elegido={dia === 0}
            onElegir={() => onSeleccionar({ tipo: "dia", dia: 0 })}
          />
        )}
        {tramo && plano.rotuloTramo && todo && (
          <RotuloTramo
            rotulo={plano.rotuloTramo}
            cierran={tramo.count}
            elegido={seleccion?.tipo === "tramo"}
            onElegir={() => onSeleccionar({ tipo: "tramo" })}
          />
        )}
        {plano.marcas.map(({ cierre, ...resto }) => (
          <Marca
            key={cierre.id}
            cierre={cierre}
            {...resto}
            elegida={seleccion?.tipo === "lic" && seleccion.id === cierre.id}
            apagada={!todo && cierre.clase !== (filtro === "tuyas" ? "tuya" : "parati")}
            onElegir={() => onSeleccionar({ tipo: "lic", id: cierre.id })}
          />
        ))}
      </svg>
    </>
  );
}
