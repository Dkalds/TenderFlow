import { Fragment, type KeyboardEvent } from "react";
import { esBandaConocida, type BandaPuntuacion } from "@/components/console/chip-banda";
import { cn, formatCompactCurrency, formatDia } from "@/lib/utils";
import { MEDIA_SIN_NOMBRE, SEPARACION_ROTULO, type MarcaColocada } from "../_lib/carta";
import type { Cierre } from "../_lib/cierres";
import { ALTO_LINEA } from "../_lib/rotulos";

/** La cota de `chip-banda.tsx`, en relleno: el SVG no tiene fondo. */
const RELLENO: Record<BandaPuntuacion, [string, string]> = {
  Caliente: ["fill-cota-hot", "fill-cota-hot-foreground"],
  Atractiva: ["fill-cota-warm", "fill-cota-warm-foreground"],
  Tibia: ["fill-cota-cold", "fill-cota-cold-foreground"],
  Descarte: ["fill-cota-skip", "fill-cota-skip-foreground"],
};

/** Las curvas pasan por debajo de lo escrito: un cerco del color del fondo las apaga ahí. */
export const CERCO = {
  paintOrder: "stroke",
  stroke: "hsl(var(--rail))",
  strokeOpacity: 0.55,
  strokeWidth: 5,
  strokeLinejoin: "round",
} as const;

export const cuandoCierra = ({ dias, dia, hora }: Cierre) =>
  `Cierra ${dias === 0 ? "hoy" : `el ${formatDia(dia, { day: "numeric", month: "short" })}`}${hora ? ` a las ${hora}` : ""}`;

/** Empieza por lo que se ve escrito (WCAG 2.5.3): quien dicta «Ayto. de Vigo» tiene que acertar. */
function nombreAccesible(cierre: Cierre, lineas: readonly string[]): string {
  const { clase, score, titulo, importe, corto, sinNombre } = cierre;
  const puntos = Math.round(score ?? 0);
  const escrito = sinNombre ? corto : (clase === "parati" ? [puntos, ...lineas] : lineas).join(" ");
  const deQuien = { tuya: "Tuya. ", parati: `Para ti, Score ${puntos}. `, otra: "" }[clase];
  const cuanto = importe == null ? "sin importe" : formatCompactCurrency(importe);
  return `${escrito}. ${deQuien}${titulo}, ${cuanto}. ${cuandoCierra(cierre)}`;
}

/** Intro y espacio, que un `<g>` no trae de serie. */
export const alPulsarTecla = (accion: () => void) => (e: KeyboardEvent) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  e.preventDefault();
  accion();
};

function Figura({ clase, dias, score, banda, sinNombre }: Cierre) {
  if (clase === "parati") {
    const [fondo, tinta] = RELLENO[esBandaConocida(banda) ? banda : "Descarte"];
    // La del filtro, que es la leyenda.
    if (sinNombre) return <rect x={-7} y={-6} width={14} height={12} rx={3} className={fondo} />;
    return (
      <>
        <rect x={-17} y={-15} width={34} height={30} rx={7} className={fondo} />
        <text y={5.5} textAnchor="middle" className={cn("font-display text-tf-lede", tinta)}>
          {Math.round(score ?? 0)}
        </text>
      </>
    );
  }
  if (clase === "otra") return <circle r={7.5} className="fill-orilla" />;
  if (dias === 0) return <circle r={9.5} strokeWidth={3} className="fill-sol stroke-rail" />;
  return (
    <>
      <circle r={9.5} className="fill-foreground" />
      <circle r={6.5} strokeWidth={3} className="fill-foreground stroke-rail" />
    </>
  );
}

/** Una licitación que se puede elegir: tuya, del Radar o, con pocas en plazo, cualquiera. */
export function Marca({
  cierre,
  sitio: { x, y, lado },
  nombre,
  pie,
  elegida,
  apagada,
  onElegir,
}: {
  cierre: Cierre;
  sitio: MarcaColocada;
  /** El nombre corto, ya en líneas. Vacío en la que va sin él. */
  nombre: readonly string[];
  /** Una línea más, sin negrita. */
  pie?: string;
  elegida: boolean;
  /** El filtro de la carta la deja fuera: se ve dónde está, pero no se elige. */
  apagada: boolean;
  onElegir: () => void;
}) {
  const lineas = pie ? [...nombre, pie] : nombre;
  const medio = cierre.sinNombre ? 8 : cierre.clase === "parati" ? 19 : 12;
  const signo = lado === "izq" ? -1 : 1;
  const primera = lado === "abajo" ? 34 : 5 - ((lineas.length - 1) * ALTO_LINEA) / 2;
  return (
    <g
      transform={`translate(${x} ${y})`}
      role="button"
      tabIndex={apagada ? -1 : 0}
      aria-pressed={elegida}
      aria-disabled={apagada || undefined}
      aria-label={nombreAccesible(cierre, lineas)}
      onClick={apagada ? undefined : onElegir}
      onKeyDown={apagada ? undefined : alPulsarTecla(onElegir)}
      className={cn("group transition-opacity duration-200 outline-none!", apagada ? "opacity-35" : "cursor-pointer")}
    >
      <circle r={cierre.sinNombre ? MEDIA_SIN_NOMBRE : 22} className="fill-transparent" />
      {elegida && (
        <>
          <circle r={medio + 11} className="fill-foreground" fillOpacity={0.13} />
          <circle r={medio + 5} className="fill-foreground" fillOpacity={0.28} />
        </>
      )}
      <Figura {...cierre} />
      {lado && !apagada && (
        <>
          {lado !== "abajo" && (
            <path d={`M${signo * (medio + 3)} 0H${signo * (SEPARACION_ROTULO - 7)}`} className="stroke-rail-muted" />
          )}
          <g
            {...CERCO}
            textAnchor={lado === "abajo" ? "middle" : lado === "izq" ? "end" : "start"}
            className="fill-foreground text-tf-body font-semibold"
          >
            {lineas.map((linea, i) => (
              // Un espacio entre líneas, que no se pinta: el texto que se lee es el del nombre accesible.
              <Fragment key={i}>
                {" "}
                <text
                  x={lado === "abajo" ? 0 : signo * SEPARACION_ROTULO}
                  y={primera + i * ALTO_LINEA}
                  className={cn("group-hover:underline", i >= nombre.length && "fill-rail-foreground font-normal")}
                >
                  {linea}
                </text>
              </Fragment>
            ))}
          </g>
        </>
      )}
      <circle
        r={medio + 9}
        strokeWidth={2}
        className="stroke-sol fill-none opacity-0 group-focus-visible:opacity-100"
      />
    </g>
  );
}
