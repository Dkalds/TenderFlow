"use client";

import { useId } from "react";

import { CIUDADES_AUTONOMAS, CONTORNOS_CCAA, VIEWBOX_ESPANA } from "@/components/charts/contornos-ccaa";
import { nombreEnMapa } from "@/components/charts/mapa-espana";
import { cn } from "@/lib/utils";
import type { Comunidad } from "../_lib/cifras";
import { agrupar } from "../_lib/formas";
import { formato, valor, type Metrica } from "../_lib/territorio";

/**
 * Del verde del marco al de la orilla, opacos: la cifra que se sale de su comunidad lleva
 * detrás un halo del mismo color. La tinta es la que se lee encima de cada uno.
 */
const TONO = {
  nada: "[--tono:color-mix(in_srgb,hsl(var(--orilla))_12%,hsl(var(--rail)))]",
  clases: [
    "[--tono:color-mix(in_srgb,hsl(var(--orilla))_40%,hsl(var(--rail)))] [--tinta:hsl(var(--foreground))]",
    "[--tono:color-mix(in_srgb,hsl(var(--orilla))_58%,hsl(var(--rail)))] [--tinta:hsl(var(--sol-foreground))]",
    "[--tono:color-mix(in_srgb,hsl(var(--orilla))_78%,hsl(var(--rail)))] [--tinta:hsl(var(--sol-foreground))]",
    "[--tono:hsl(var(--orilla))] [--tinta:hsl(var(--sol-foreground))]",
  ],
};

// Las cifras de los archipiélagos van al lado: encima de una isla no caben.
const AL_LADO: Readonly<Record<string, { x: number; y: number }>> = {
  "Islas Baleares": { x: 893, y: 474 },
  Canarias: { x: 762, y: 818 },
};
/** En un móvil sus cifras se pisan entre sí: las da la tabla. */
const SIN_SITIO = new Set(["Cantabria", "La Rioja", "Navarra", "País Vasco"]);

/** Las comunidades de más oscuro a más claro según la métrica. La tabla de debajo dice lo mismo. */
export function Mapa({
  comunidades,
  metrica,
  elegida,
  onElegir,
}: {
  comunidades: readonly Comunidad[];
  metrica: Metrica;
  elegida: string | null;
  onElegir: (ccaa: string) => void;
}) {
  const rayas = useId();
  const deMapa = new Map(comunidades.map((c) => [nombreEnMapa(c.ccaa), c]));
  const valores = [...new Set(comunidades.map((c) => valor(c, metrica)).filter((v) => v != null))].sort(
    (a, b) => a - b,
  );
  const grupos = agrupar(valores, 4);
  // Con menos de cuatro grupos se usan los más claros.
  const tonoDe = (i: number) => TONO.clases[i + 4 - grupos.length];
  const dice = formato[metrica];
  const contorno = elegida && CONTORNOS_CCAA.find((c) => c.nombre === nombreEnMapa(elegida));

  const region = (nombre: string) => {
    const c = deMapa.get(nombre);
    const v = c ? valor(c, metrica) : null;
    return {
      c,
      v,
      tono: v == null ? TONO.nada : tonoDe(grupos.findIndex((g) => g.includes(v))),
      relleno: c?.incompleta ? `url(#${rayas})` : "var(--tono)",
      detalle: `${c?.ccaa ?? nombre}: ${c?.incompleta ? "datos incompletos" : v != null ? dice(v) : metrica === "licitaciones" ? "ninguna" : "muy pocos casos"}`,
      alPulsar: c && (() => onElegir(c.ccaa)),
    };
  };
  const hayVacias = comunidades.some((c) => !c.incompleta && valor(c, metrica) == null);

  return (
    <figure>
      <svg
        viewBox={VIEWBOX_ESPANA}
        role="img"
        aria-label="Mapa de España, con los mismos datos que la tabla de debajo"
        className="mx-auto block h-76 w-full @3xl:h-115 @5xl:h-130"
      >
        <defs>
          <pattern
            id={rayas}
            width="12"
            height="12"
            patternUnits="userSpaceOnUse"
            patternTransform="rotate(45)"
            className={TONO.nada}
          >
            <rect width="12" height="12" className="fill-(--tono)" />
            <path d="M0 0V12" strokeWidth="4" className="stroke-rail-muted/70" />
          </pattern>
        </defs>
        {CONTORNOS_CCAA.map(({ nombre, d }) => {
          const { tono, relleno, detalle, alPulsar } = region(nombre);
          return (
            <path
              key={nombre}
              d={d}
              fill={relleno}
              strokeWidth={2.5}
              strokeLinejoin="round"
              onClick={alPulsar}
              className={cn(
                tono,
                "stroke-rail hover:stroke-foreground transition-colors duration-110",
                alPulsar && "cursor-pointer",
              )}
            >
              <title>{detalle}</title>
            </path>
          );
        })}
        {CIUDADES_AUTONOMAS.map(({ nombre, x, y }) => {
          const { tono, relleno, detalle, alPulsar } = region(nombre);
          return (
            <circle
              key={nombre}
              cx={x}
              cy={y}
              r={9}
              fill={relleno}
              strokeWidth={2}
              onClick={alPulsar}
              className={cn(tono, "stroke-rail-muted hover:stroke-foreground", alPulsar && "cursor-pointer")}
            >
              <title>{detalle}</title>
            </circle>
          );
        })}
        {contorno && (
          <g className="pointer-events-none fill-none" strokeLinejoin="round">
            <path d={contorno.d} strokeWidth={11} className="stroke-cumbre-meses" />
            <path d={contorno.d} strokeWidth={5} className="stroke-foreground" />
          </g>
        )}
        {CONTORNOS_CCAA.map(({ nombre, x, y }) => {
          const { v, tono } = region(nombre);
          const fuera = AL_LADO[nombre];
          if (v == null) return null;
          return (
            <text
              key={nombre}
              x={fuera?.x ?? x}
              y={fuera?.y ?? y}
              textAnchor="middle"
              dominantBaseline="central"
              aria-hidden="true"
              strokeWidth={8}
              strokeLinejoin="round"
              className={cn(
                // En unidades del dibujo, que encoge con la pantalla: cuanto más estrecha, más grande.
                "@max-xl:text-tf-hero text-tf-display @5xl:text-tf-title pointer-events-none font-semibold [paint-order:stroke]",
                fuera ? "fill-foreground stroke-rail" : cn(tono, "fill-(--tinta) stroke-(--tono)"),
                SIN_SITIO.has(nombre) && "@max-xl:hidden",
              )}
            >
              {metrica === "presupuesto" ? `${Math.round(v / 1000)} mil` : dice(v)}
            </text>
          );
        })}
      </svg>
      <figcaption className="text-tf-meta text-rail-foreground mt-3 flex flex-wrap gap-x-4 gap-y-1.5 md:justify-end">
        {grupos.map((g, i) => (
          <Clave key={g[0]} className={cn(tonoDe(i), "bg-(--tono)")}>
            {g.length === 1 ? dice(g[0]) : `${dice(g[0])} a ${dice(g[g.length - 1])}`}
          </Clave>
        ))}
        {hayVacias && (
          <Clave className={cn(TONO.nada, "bg-(--tono)")}>
            {metrica === "licitaciones" ? "Ninguna" : "Muy pocos casos"}
          </Clave>
        )}
        {comunidades.some((c) => c.incompleta) && (
          <Clave className="bg-[repeating-linear-gradient(-45deg,hsl(var(--rail-muted)/0.7)_0_2px,transparent_2px_5px)]">
            Datos incompletos
          </Clave>
        )}
      </figcaption>
    </figure>
  );
}

const Clave = ({ className, children }: { className: string; children: React.ReactNode }) => (
  <span className="flex items-center gap-1.5">
    <span aria-hidden="true" className={cn("size-3.5 flex-none rounded-sm", className)} />
    {children}
  </span>
);
