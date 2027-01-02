import type { ReactNode } from "react";

import { CIUDADES_AUTONOMAS, CONTORNOS_CCAA, VIEWBOX_ESPANA } from "@/components/charts/contornos-ccaa";
import { cn, formatNumber } from "@/lib/utils";

/**
 * El dibujo del mapa por comunidades, sin estado: vale en servidor (portada) y
 * dentro de `SpainMap`, que le añade el filtro y la etiqueta flotante.
 *
 * La escala va por **cuantiles**, no lineal: Madrid concentra tanto que en una
 * lineal las otras dieciséis se quedaban en el mismo tono. Cuatro clases con el
 * acento de la casa y su leyenda con los cortes reales.
 */

/** Grafías de las fuentes que no son la del mapa. */
const ALIAS: Record<string, string> = {
  "comunidad de madrid": "Madrid",
  catalunya: "Cataluña",
  euskadi: "País Vasco",
  "pais vasco": "País Vasco",
  "comunitat valenciana": "Comunidad Valenciana",
  valencia: "Comunidad Valenciana",
  andalucia: "Andalucía",
  "castilla y leon": "Castilla y León",
  "castilla la mancha": "Castilla-La Mancha",
  "principado de asturias": "Asturias",
  "comunidad foral de navarra": "Navarra",
  aragon: "Aragón",
  "región de murcia": "Murcia",
  "region de murcia": "Murcia",
  "illes balears": "Islas Baleares",
  baleares: "Islas Baleares",
  "islas canarias": "Canarias",
};

const CANONICOS = new Map([...CONTORNOS_CCAA, ...CIUDADES_AUTONOMAS].map((c) => [c.nombre.toLowerCase(), c.nombre]));

export function nombreEnMapa(nombre: string): string {
  const clave = nombre.toLowerCase().trim();
  return ALIAS[clave] ?? CANONICOS.get(clave) ?? nombre;
}

/** Cada clase, con su relleno y la tinta que se lee encima. */
const CLASES = [
  { relleno: "fill-muted", fondo: "bg-muted", tinta: "fill-muted-foreground" },
  { relleno: "fill-primary-ramp-1", fondo: "bg-primary-ramp-1", tinta: "fill-foreground" },
  { relleno: "fill-primary-ramp-2", fondo: "bg-primary-ramp-2", tinta: "fill-foreground" },
  // `line-strong` (50 %) y no `ramp-3` (55 %): con esa, la cifra baja de 4,5:1 en oscuro.
  {
    relleno: "fill-primary-line-strong",
    fondo: "bg-primary-line-strong",
    tinta: "fill-foreground",
  },
  { relleno: "fill-primary-ramp-4", fondo: "bg-primary-ramp-4", tinta: "fill-primary-foreground" },
] as const;

/**
 * Clase (1 a 4) de cada valor según su posición entre los demás. Dos valores
 * iguales caen siempre en la misma, y un cero o una comunidad sin dato, en la 0.
 */
export function clasesPorCuantil(valores: Iterable<number>): (valor: number | undefined) => number {
  const orden = [...valores].filter((v) => v > 0).sort((a, b) => a - b);
  return (valor) => {
    if (valor == null || valor <= 0) return 0;
    const puesto = orden.findIndex((v) => v >= valor);
    return 1 + Math.min(3, Math.floor((puesto / orden.length) * 4));
  };
}

/**
 * Cifra abreviada con las abreviaturas castellanas («1,5 mil M», «2,3 M»,
 * «4,5 mil»): una «B» se leería como billón (10¹²).
 */
export function formatCompacto(n: number): string {
  const unDecimal = (x: number) => formatNumber(Math.round(x * 10) / 10);
  if (n >= 1_000_000_000) return `${unDecimal(n / 1_000_000_000)} mil M`;
  if (n >= 1_000_000) return `${unDecimal(n / 1_000_000)} M`;
  if (n >= 1_000) return `${unDecimal(n / 1_000)} mil`;
  return formatNumber(n);
}

// Los dos archipiélagos llevan la cifra al lado: encima de una isla no cabe.
const ETIQUETA_FUERA: Record<string, { x: number; y: number }> = {
  "Islas Baleares": { x: 893, y: 474 },
  Canarias: { x: 762, y: 818 },
};

export function MapaEspana({
  valores,
  region,
  resaltada,
  elegidas,
}: {
  /** Valor por comunidad, con el nombre del mapa (`nombreEnMapa`). */
  valores: ReadonlyMap<string, number>;
  /** Envuelve cada comunidad: un botón que filtra, un enlace o solo un `<g>`. */
  region: (nombre: string, valor: number | undefined, dibujo: ReactNode) => ReactNode;
  /** La del puntero o el foco. */
  resaltada?: string | null;
  /** Las del filtro: su borde las distingue, que el tono de relleno ya dice la cifra. */
  elegidas?: ReadonlySet<string>;
}) {
  const clase = clasesPorCuantil(valores.values());
  const grosor = (nombre: string) => (nombre === resaltada ? 5 : elegidas?.has(nombre) ? 3 : 0);

  return (
    <svg viewBox={VIEWBOX_ESPANA} className="block h-auto w-full">
      {/* El recuadro dice que Canarias no está ahí; la escala sí es la misma. */}
      <path d="M560 840V640H1000" className="stroke-border fill-none" strokeWidth={1.5} />
      {CONTORNOS_CCAA.map(({ nombre, d, x, y }) => {
        const valor = valores.get(nombre);
        const estilo = CLASES[clase(valor)];
        const fuera = ETIQUETA_FUERA[nombre];
        return region(
          nombre,
          valor,
          <>
            <path d={d} className={cn("stroke-card", estilo.relleno)} strokeWidth={2} strokeLinejoin="round" />
            {valor != null && (
              <text
                x={fuera?.x ?? x}
                y={fuera?.y ?? y}
                textAnchor="middle"
                dominantBaseline="central"
                aria-hidden="true"
                className={cn(
                  // El SVG encoge con la pantalla: en móvil, 20 unidades son 7 px.
                  "tf-tnum max-sm:text-tf-hero pointer-events-none font-medium",
                  fuera ? "fill-foreground" : estilo.tinta,
                )}
                fontSize={20}
              >
                {formatCompacto(valor)}
              </text>
            )}
          </>,
        );
      })}
      {CIUDADES_AUTONOMAS.map(({ nombre, x, y }) => {
        const valor = valores.get(nombre);
        return region(
          nombre,
          valor,
          <circle
            cx={x}
            cy={y}
            r={8}
            className={cn("stroke-muted-foreground", CLASES[clase(valor)].relleno)}
            strokeWidth={1.5}
          />,
        );
      })}
      {/* Encima de todas: el borde de una comunidad lo taparían sus vecinas. */}
      <g className="stroke-foreground pointer-events-none fill-none" strokeLinejoin="round">
        {CONTORNOS_CCAA.map(
          ({ nombre, d }) => grosor(nombre) > 0 && <path key={nombre} d={d} strokeWidth={grosor(nombre)} />,
        )}
        {CIUDADES_AUTONOMAS.map(
          ({ nombre, x, y }) =>
            grosor(nombre) > 0 && <circle key={nombre} cx={x} cy={y} r={10} strokeWidth={grosor(nombre)} />,
        )}
      </g>
    </svg>
  );
}

/** Los cuatro tramos con su primer y último valor real, de menos a más. */
export function LeyendaMapa({ valores, titulo }: { valores: ReadonlyMap<string, number>; titulo: string }) {
  const clase = clasesPorCuantil(valores.values());
  const tramos = [1, 2, 3, 4].flatMap((n) => {
    const suyos = [...valores.values()].filter((v) => clase(v) === n);
    return suyos.length > 0 ? [{ n, desde: Math.min(...suyos), hasta: Math.max(...suyos) }] : [];
  });
  if (tramos.length === 0) return null;
  return (
    <div className="text-muted-foreground text-tf-meta flex flex-wrap items-center gap-x-4 gap-y-1">
      <span>{titulo}</span>
      {tramos.map(({ n, desde, hasta }) => (
        <span key={n} className="tf-tnum flex items-center gap-1.5">
          <span className={cn("h-2.5 w-4 rounded-sm", CLASES[n].fondo)} aria-hidden="true" />
          {desde === hasta ? formatCompacto(desde) : `${formatCompacto(desde)} – ${formatCompacto(hasta)}`}
        </span>
      ))}
    </div>
  );
}
