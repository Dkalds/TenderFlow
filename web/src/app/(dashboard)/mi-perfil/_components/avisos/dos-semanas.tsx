"use client";

/**
 * Las dos últimas semanas con los ajustes de hoy, y las dos que vienen. Encima
 * del agua, lo que te habría interrumpido; debajo, lo que habría esperado. A la
 * derecha de hoy, los plazos y la calma de la pausa.
 */

import { useMemo, useState } from "react";
import { Sitio } from "@/components/console/sitio";
import { useValoresAnimados } from "@/hooks/use-valores-animados";
import { cn, formatPartesDia } from "@/lib/utils";
import {
  marcasDe,
  rotulosDePlazos,
  SUPERFICIE_Y,
  superficieDe,
  xDeDia,
  type Marca,
  type Repaso,
} from "../../_lib/avisos";
import { LIENZO, trazoDePuntos } from "../../_lib/mar";
import { CapaDePuntos, Puntos, PuntoSenalado } from "../capa-de-puntos";

const DIAS_CON_FECHA = [-14, -7, 7, 14];
const enPct = (d: number) => `${xDeDia(d) / 10}%`;
const fechaCorta = (hoy: string, d: number) =>
  formatPartesDia(new Date(Date.parse(hoy) + d * 86_400_000), { day: "numeric", month: "short", timeZone: "UTC" });

export function DosSemanas({
  repaso,
  pausa,
  relevo,
}: {
  repaso: Repaso | undefined;
  /** Días que quedan de pausa; 0 si no hay. */
  pausa: number;
  /** Quién recibe los plazos mientras dura. */
  relevo: string | null;
}) {
  const [senalada, setSenalada] = useState(-1);
  const marcas = useMemo<Marca[]>(() => (repaso ? marcasDe(repaso, pausa, relevo) : []), [repaso, pausa, relevo]);
  const alturas = useValoresAnimados(useMemo(() => marcas.map((m) => m.y), [marcas]));
  const sitios = marcas.map(({ x }, i) => ({ x, y: alturas[i] }));
  const trazo = (clase: Marca["clase"]) => trazoDePuntos(sitios.filter((_, i) => marcas[i].clase === clase));
  const superficie = superficieDe(repaso, pausa);
  const rotulos = repaso ? rotulosDePlazos(repaso, pausa, relevo) : [];
  const hoy = xDeDia(0);

  return (
    <div className="relative h-[270px] overflow-x-clip">
      <svg
        viewBox={`0 0 ${LIENZO.ancho} ${LIENZO.alto}`}
        preserveAspectRatio="none"
        aria-hidden="true"
        className="absolute inset-0 h-full w-full"
      >
        <path d={`${superficie}L${LIENZO.ancho} ${LIENZO.alto}L0 ${LIENZO.alto}Z`} className="fill-rio-2" />
        {pausa > 0 && (
          <rect
            x={hoy}
            y="0"
            width={Math.min(xDeDia(pausa) - hoy, LIENZO.ancho - hoy)}
            height={LIENZO.alto}
            className="fill-rail opacity-50"
          />
        )}
        <path d={superficie} fill="none" className="stroke-orilla" strokeWidth="3" vectorEffect="non-scaling-stroke" />
        <path d={`M${hoy} 0V${LIENZO.alto}`} className="stroke-sol" strokeWidth="2" vectorEffect="non-scaling-stroke" />
        <Puntos d={trazo("espera")} clase="stroke-orilla" grosor={10} />
        <Puntos d={trazo("momento")} clase="stroke-sol" grosor={13} />
        <Puntos d={trazo("plazo")} clase="stroke-rail-foreground" grosor={15} />
        <Puntos d={trazo("plazo")} clase="stroke-rail" grosor={7} />
        <PuntoSenalado sitio={sitios[senalada]} />
      </svg>

      <Sitio x={enPct(0)} y={0}>
        <span className="text-tf-body text-sol -translate-x-full px-2.5 font-semibold">Hoy</span>
      </Sitio>
      {rotulos.map(({ dia, d, titulo, detalle, fila }) =>
        fila === null ? null : (
          <Sitio
            key={dia}
            x={enPct(d)}
            y={fila === 0 ? SUPERFICIE_Y - 50 : SUPERFICIE_Y - 90}
            className="max-lg:hidden"
          >
            <span
              className={cn(
                "text-tf-meta text-rail-foreground w-32 leading-tight",
                // Pegado a hoy, se abre hacia la derecha para no pisar la línea.
                d < 2 ? "pl-2.5" : "-translate-x-1/2 text-center",
              )}
            >
              <span className="block truncate font-semibold">{titulo}</span>
              <span className="block truncate">{detalle}</span>
            </span>
          </Sitio>
        ),
      )}
      {pausa > 0 && (
        <Sitio x={enPct(Math.min(pausa, 16) / 2)} y={172}>
          <span className="font-display text-tf-lede text-rail-foreground -translate-x-1/2 font-semibold whitespace-nowrap">
            En pausa
          </span>
        </Sitio>
      )}
      {repaso &&
        DIAS_CON_FECHA.map((d) => (
          <Sitio key={d} x={enPct(d)} y={LIENZO.alto - 26}>
            <span className="text-tf-meta text-rail-foreground -translate-x-1/2 whitespace-nowrap">
              {fechaCorta(repaso.hoy, d)}
            </span>
          </Sitio>
        ))}

      <CapaDePuntos
        sitios={sitios}
        preferido={(i) => marcas[i].clase !== "espera"}
        senalada={senalada}
        onSenalar={setSenalada}
      >
        {marcas[senalada]?.texto}
      </CapaDePuntos>

      <Lista titulo="Al momento" marcas={marcas.filter((m) => m.clase === "momento")} />
      <Lista titulo="Sin interrumpirte" marcas={marcas.filter((m) => m.clase === "espera")} />
      <Lista titulo="Plazos de las dos semanas que vienen" marcas={marcas.filter((m) => m.clase === "plazo")} />
    </div>
  );
}

/** Lo mismo que el dibujo, para quien no lo ve. */
function Lista({ titulo, marcas }: { titulo: string; marcas: readonly Marca[] }) {
  if (marcas.length === 0) return null;
  return (
    <ul aria-label={titulo} className="sr-only">
      {marcas.map((marca, i) => (
        <li key={i}>{marca.texto}</li>
      ))}
    </ul>
  );
}
