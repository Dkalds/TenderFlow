"use client";

/**
 * Un edificio por tecnología y una ventana por concurso abierto: encendida si la
 * empresa puede presentarse, en amarillo si se encendería con lo marcado. El más
 * barato está abajo.
 */

import { useMediaQuery } from "@/hooks/use-media-query";
import { medidas } from "@/lib/medidas";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatNumber } from "@/lib/utils";
import {
  type Alcance,
  concursosDe,
  type EstadoVentana,
  estadoCon,
  type Fachada,
  fachadaDe,
  type Pintable,
  seEncienden,
  VENTANA,
} from "../../_lib/alcance";

/** Lo que se mira en el panel de al lado: una tecnología entera o uno de sus concursos. */
export interface Mirada {
  tecnologia: string;
  concurso?: string;
}

const NADA: ReadonlySet<string> = new Set();
/** Lo que sobresale del tejado. */
const TEJADO = 38;
const ALTO_ANCHO = 306;
const ALTO_ESTRECHO = 190;

const PINTURA: Record<EstadoVentana, string> = {
  cumple: "fill-cumbre-cima stroke-cumbre-cima",
  encendida: "fill-sol stroke-sol",
  por_comprobar: "fill-rail stroke-cumbre-cima",
  falta: "fill-rail stroke-rail-muted/50",
  sin_leer: "fill-cumbre-oferta stroke-cumbre-oferta",
};
const PERSIANA = Array.from({ length: 5 }, (_, i) => `M0 ${3 + i * 9}h${VENTANA.ancho}`).join("");

const CLAVES: [EstadoVentana, string][] = [
  ["cumple", "Puedes presentarte"],
  ["encendida", "Se encendería"],
  ["falta", "Te falta algo"],
  ["por_comprobar", "Por comprobar"],
  // También los leídos que no traen ninguno: no se puede decir que estén sin leer.
  ["sin_leer", "Sin requisitos leídos"],
];

/** Solo los estados que se ven en la ciudad. */
export function Leyenda({ alcance, marcadas }: { alcance: Alcance; marcadas: ReadonlySet<string> }) {
  const hay = new Set(concursosDe(alcance).map((concurso) => estadoCon(concurso, marcadas)));
  return (
    <ul className="text-tf-body text-rail-muted flex flex-wrap gap-x-5 gap-y-1.5">
      {CLAVES.filter(([estado]) => hay.has(estado)).map(([estado, texto]) => (
        <li key={estado} className="flex items-center gap-2">
          <svg viewBox="-2 -2 42 46" className="h-4 w-3.5 flex-none" aria-hidden="true">
            <Ventana estado={estado} />
          </svg>
          {texto}
        </li>
      ))}
    </ul>
  );
}

/** La misma escala para todos: el alto de un edificio se compara con el de al lado. */
export function escalaDe(fachadas: readonly Fachada[], ancha: boolean): number {
  return Math.min(1, (ancha ? ALTO_ANCHO : ALTO_ESTRECHO) / (Math.max(...fachadas.map(({ alto }) => alto)) + TEJADO));
}

export function Ciudad({
  alcance,
  marcadas = NADA,
  mirada = null,
  onMirar,
}: {
  alcance: Alcance;
  marcadas?: ReadonlySet<string>;
  mirada?: Mirada | null;
  /** Sin él, la ciudad solo se mira: no hay panel al lado que cambiar. */
  onMirar?: (mirada: Mirada) => void;
}) {
  const ancha = useMediaQuery("(min-width: 48rem)");
  const edificios = (alcance.tecnologias ?? []).map((edificio) => {
    const concursos = edificio.licitaciones ?? [];
    return { ...edificio, concursos, fachada: fachadaDe(concursos.length) };
  });
  const escala = escalaDe(
    edificios.map(({ fachada }) => fachada),
    ancha,
  );
  return (
    <ul className="relative flex min-w-max items-end gap-3 md:gap-6">
      {edificios.map(({ tecnologia, concursos, cumple, fachada }, i) => {
        const nombre = nombreTecnologia(tecnologia);
        const mas = seEncienden(concursos, marcadas);
        const esta = mirada?.tecnologia === tecnologia;
        return (
          <li key={tecnologia} data-torre={tecnologia} className="flex-none">
            <Marco
              pulsado={esta}
              onPulsar={
                onMirar &&
                ((target) => {
                  // En estrecho una ventana es más pequeña que un dedo: se elige el edificio.
                  const ventana = ancha ? target.closest<SVGElement>("[data-concurso]") : null;
                  onMirar({ tecnologia, concurso: ventana?.dataset.concurso });
                })
              }
            >
              <Edificio
                fachada={fachada}
                escala={escala}
                tejado={i % 4}
                concursos={concursos}
                marcadas={marcadas}
                entero={esta && !mirada.concurso}
                mirado={esta ? mirada.concurso : undefined}
              />
              <span className="flex h-14 flex-col justify-center pr-2">
                <span className="text-tf-body group-aria-pressed:text-sol truncate font-semibold">{nombre}</span>{" "}
                <span className="text-tf-body text-rail-muted tf-tnum">
                  {!concursos.length ? (
                    "sin concursos"
                  ) : alcance.declarada || mas ? (
                    <>
                      <span className={cn(mas > 0 && "text-sol font-semibold")}>{formatNumber(cumple + mas)}</span> de{" "}
                      {formatNumber(concursos.length)}
                    </>
                  ) : (
                    // Sin nada declarado, «0 de 5» diría que no se llega a ninguno.
                    `${formatNumber(concursos.length)} ${concursos.length === 1 ? "concurso" : "concursos"}`
                  )}
                </span>
              </span>
            </Marco>
          </li>
        );
      })}
    </ul>
  );
}

/** El edificio con su rótulo: un botón si se puede elegir. */
function Marco({
  pulsado,
  onPulsar,
  children,
}: {
  pulsado: boolean;
  onPulsar?: (donde: Element) => void;
  children: React.ReactNode;
}) {
  if (!onPulsar) return <div className="pointer-events-none">{children}</div>;
  return (
    <button
      type="button"
      aria-pressed={pulsado}
      onClick={({ target }) => onPulsar(target as Element)}
      className="group block cursor-pointer text-left"
    >
      {children}
    </button>
  );
}

export function Edificio({
  fachada,
  escala,
  tejado,
  concursos,
  marcadas = NADA,
  entero = false,
  mirado,
}: {
  fachada: Fachada;
  escala: number;
  tejado: number;
  concursos: readonly Pintable[];
  marcadas?: ReadonlySet<string>;
  entero?: boolean;
  mirado?: string;
}) {
  const { ancho, alto, ventanas } = fachada;
  return (
    <svg
      aria-hidden="true"
      viewBox={`-2 ${-TEJADO} ${ancho + 4} ${alto + TEJADO}`}
      ref={medidas({ width: `${(ancho + 4) * escala}px` })}
      className="block h-auto origin-bottom"
    >
      <g className="fill-cumbre-oferta">
        {tejado === 0 ? <rect x={ancho * 0.22} y={-26} width={3} height={30} /> : null}
        {tejado === 1 ? <rect x={ancho * 0.5} y={-12} width={ancho * 0.34} height={16} /> : null}
        {tejado === 2 ? <rect x={ancho * 0.5} y={-TEJADO} width={3} height={42} /> : null}
        {tejado === 3 ? <rect x={ancho * 0.14} y={-9} width={ancho * 0.26} height={13} /> : null}
        <path
          d={`M0 ${alto}V6q0-6 6-6h${ancho - 12}q6 0 6 6V${alto}`}
          strokeWidth={2.5}
          className={cn("group-hover:stroke-rail-muted", entero && "stroke-rail-foreground")}
        />
      </g>
      {concursos.map((concurso, i) => (
        <g
          key={concurso.id_externo}
          data-concurso={concurso.id_externo}
          transform={`translate(${ventanas[i].x} ${ventanas[i].y})`}
        >
          <Ventana estado={estadoCon(concurso, marcadas)} />
          {concurso.id_externo === mirado ? (
            <rect
              x={-6}
              y={-6}
              width={VENTANA.ancho + 12}
              height={VENTANA.alto + 12}
              rx={7}
              strokeWidth={3}
              className="stroke-rail-foreground fill-none"
            />
          ) : null}
        </g>
      ))}
    </svg>
  );
}

function Ventana({ estado }: { estado: EstadoVentana }) {
  return (
    <>
      <rect
        width={VENTANA.ancho}
        height={VENTANA.alto}
        rx={3}
        strokeWidth={2}
        className={cn("hover:stroke-rail-foreground transition-colors duration-300", PINTURA[estado])}
      />
      {estado === "sin_leer" ? (
        <path d={PERSIANA} strokeWidth={4} className="stroke-rail-muted/40 pointer-events-none" />
      ) : null}
    </>
  );
}
