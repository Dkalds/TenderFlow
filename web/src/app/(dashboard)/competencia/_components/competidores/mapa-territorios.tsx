"use client";

/**
 * Un mapa ya calculado, dibujado: países que se pulsan con ratón o teclado, islas alrededor
 * y el contorno de lo elegido. Lo usan la competencia (cada país, una empresa) y el análisis
 * de una empresa (cada país, quien le compra).
 */

import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/hooks/use-media-query";
import { cn } from "@/lib/utils";

import { LIENZO_ANCHO, LIENZO_ESTRECHO, type Mapa } from "../../_lib/territorios";

/** El lienzo de esta pantalla: apaisado o, en móvil, casi cuadrado y con menos países. */
export const useLienzo = () => (useMediaQuery("(min-width: 48rem)") ? LIENZO_ANCHO : LIENZO_ESTRECHO);

/** Lo que el dibujo necesita saber de una pieza. */
export interface Territorio {
  /** Su nombre accesible, con las cifras. */
  dice: string;
  relleno: string;
  tinta: string;
  /** Lo que va debajo del nombre, si cabe. */
  cifra: string;
  rellenoIsla: string;
}

export function MapaTerritorios({
  mapa,
  etiqueta,
  de,
  elegida,
  rival,
  conCosta = false,
  onPulsar,
}: {
  mapa: Mapa;
  etiqueta: string;
  de: (id: string) => Territorio | undefined;
  elegida: string | undefined;
  rival?: string;
  /** La costa en amarillo: todo el país es de una sola empresa. */
  conCosta?: boolean;
  onPulsar: (id: string) => void;
}) {
  const contorno = (id: string | undefined) =>
    id && (mapa.paises.find((p) => p.id === id)?.d ?? mapa.islas.find((i) => i.id === id)?.d);

  return (
    <svg
      viewBox={`0 0 ${mapa.ancho} ${mapa.alto}`}
      role="group"
      aria-label={etiqueta}
      className="block h-auto w-full overflow-visible"
    >
      {mapa.aguas.map((d, i) => (
        <path key={i} d={d} className="stroke-rail-line fill-none" />
      ))}
      {/* Con teclado se llega a ellas por la tabla de más abajo o, en el análisis, por la lista de organismos. */}
      <g aria-hidden="true">
        {mapa.islas.map(({ id, d }) => {
          const isla = de(id);
          if (!isla) return null;
          return (
            <path
              key={id}
              d={d}
              onClick={() => onPulsar(id)}
              className={cn("hover:fill-cumbre-cima cursor-pointer transition-[fill] duration-200", isla.rellenoIsla)}
            >
              <title>{isla.dice}</title>
            </path>
          );
        })}
      </g>
      {mapa.paises.map(({ id, d, rotulo }) => {
        const pais = de(id);
        if (!pais) return null;
        return (
          <g
            key={id}
            role="button"
            tabIndex={rotulo ? 0 : -1}
            aria-label={pais.dice}
            aria-pressed={id === elegida || id === rival}
            onClick={() => onPulsar(id)}
            onKeyDown={(evento) => {
              if (evento.key !== "Enter" && evento.key !== " ") return;
              evento.preventDefault();
              onPulsar(id);
            }}
            className="group cursor-pointer outline-none"
          >
            <title>{pais.dice}</title>
            <path
              d={d}
              strokeWidth={2.4}
              strokeLinejoin="round"
              className={cn(
                "stroke-rail group-focus-visible:stroke-foreground transition-[fill,filter] duration-200 group-hover:brightness-110 group-focus-visible:stroke-4",
                pais.relleno,
              )}
            />
            {rotulo ? (
              <text
                x={rotulo.x}
                textAnchor="middle"
                className={cn("pointer-events-none transition-[fill] duration-200", pais.tinta)}
              >
                {rotulo.lineas.map((linea) => (
                  <tspan
                    key={linea.texto}
                    x={rotulo.x}
                    y={linea.y}
                    fontSize={rotulo.talla}
                    className="font-display font-semibold"
                  >
                    {linea.texto}
                  </tspan>
                ))}
                <tspan x={rotulo.x} y={rotulo.cifra.y} fontSize={rotulo.cifra.talla} className="tf-tnum">
                  {pais.cifra}
                </tspan>
              </text>
            ) : null}
          </g>
        );
      })}
      {conCosta ? (
        <path
          d={mapa.costa}
          strokeWidth={2.4}
          strokeLinejoin="round"
          className="stroke-sol/55 pointer-events-none fill-none"
        />
      ) : null}
      {[
        { d: contorno(rival), clase: "stroke-foreground", guiones: "7 5" },
        { d: contorno(elegida), clase: "stroke-sol", guiones: undefined },
      ].map(({ d, clase, guiones }) =>
        d ? (
          <path
            key={clase}
            d={d}
            strokeWidth={4}
            strokeDasharray={guiones}
            strokeLinejoin="round"
            className={cn("pointer-events-none fill-none", clase)}
          />
        ) : null,
      )}
    </svg>
  );
}

/** Con las cotas de los dos lienzos: el mapa aparece donde estaba. */
export function MapaCargando() {
  return <Skeleton className="aspect-[374/400] w-full rounded-xl md:aspect-[900/470]" />;
}
