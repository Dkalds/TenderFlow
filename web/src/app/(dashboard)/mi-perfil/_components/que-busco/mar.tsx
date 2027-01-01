"use client";

/**
 * El mar: cada licitación abierta es un punto. A la derecha, más importe; más
 * hondo, más puntuación. Debajo, el rango de importe que te interesa.
 *
 * Con el teclado y con lector de pantalla se llega a lo mismo por el buscador
 * y por la lista de «Lo primero de tu Radar»; el dibujo no es una parada.
 */

import { useMemo, useState } from "react";
import * as SliderPrimitive from "@radix-ui/react-slider";
import { Sitio } from "@/components/console/sitio";
import type { ScoringPreview } from "@/lib/api-types";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { useValoresAnimados } from "@/hooks/use-valores-animados";
import {
  AGUAS,
  importeEnPosicion,
  LIENZO,
  posicionDeImporte,
  posicionVecina,
  SUPERFICIE,
  trazoDePuntos,
  xDeImporte,
  yDeScore,
  type Punto,
  type Sitio as SitioPunto,
} from "../../_lib/mar";
import { CapaDePuntos, Puntos, PuntoSenalado } from "../capa-de-puntos";

const CLASE_AGUA = { tibia: "fill-rio-2", atractiva: "fill-rio-3", caliente: "fill-rio-5" } as const;
const FONDO_CALIENTE = 75;

export interface Rango {
  importe_min: number | null;
  importe_max: number | null;
}

export function Mar({
  previa,
  rango,
  elegida = null,
  onElegir,
}: {
  previa: ScoringPreview | undefined;
  rango: Rango;
  elegida?: string | null;
  onElegir?: (licitacionId: string) => void;
}) {
  const [senalada, setSenalada] = useState(-1);
  // Por id: el mismo punto ocupa siempre el mismo puesto, y al cambiar el perfil se ve cuál sube y cuál se hunde.
  const puntos = useMemo<Punto[]>(
    () => [...(previa?.puntos ?? [])].sort((a, b) => (a.id_externo < b.id_externo ? -1 : 1)),
    [previa?.puntos],
  );
  const scores = useValoresAnimados(useMemo(() => puntos.map((p) => p.score), [puntos]));
  const sitios = puntos.map(({ importe }, i): SitioPunto => ({ x: xDeImporte(importe), y: yDeScore(scores[i]) }));
  const trazo = (elige: (punto: Punto) => boolean) => trazoDePuntos(sitios.filter((_, i) => elige(puntos[i])));

  const desde = rango.importe_min === null ? 0 : xDeImporte(rango.importe_min);
  const hasta = rango.importe_max === null ? LIENZO.ancho : xDeImporte(rango.importe_max);
  const marcada = puntos.findIndex((p) => p.id_externo === elegida);
  const punto = puntos[senalada];

  return (
    <div className="relative h-[270px]">
      <p className="sr-only">
        {previa &&
          `${previa.para_ti} licitaciones para ti de ${previa.total_scored} puntuadas, colocadas por importe y por puntuación.`}
      </p>
      <svg
        viewBox={`0 0 ${LIENZO.ancho} ${LIENZO.alto}`}
        preserveAspectRatio="none"
        aria-hidden="true"
        className="absolute inset-0 h-full w-full"
      >
        {AGUAS.map(({ clave, dibujo }) => (
          <path key={clave} d={dibujo} className={CLASE_AGUA[clave]} />
        ))}
        <path d={SUPERFICIE} fill="none" className="stroke-orilla" strokeWidth="3" vectorEffect="non-scaling-stroke" />
        <g className="opacity-35">
          <Puntos d={trazo((p) => p.encaje !== "para_ti")} clase="stroke-orilla" grosor={5} />
        </g>
        {/* Encajan por lo que haces, pero se quedan fuera por importe o por zona. */}
        <Puntos
          d={trazo((p) => ["importe_max", "importe_min", "zona"].includes(p.encaje))}
          clase="stroke-orilla"
          grosor={9}
        />
        <Puntos
          d={trazo((p) => ["importe_max", "importe_min", "zona"].includes(p.encaje))}
          clase="stroke-rio-5"
          grosor={5}
        />
        <Puntos
          d={trazo((p) => p.encaje === "para_ti" && p.score < FONDO_CALIENTE)}
          clase="stroke-rail-foreground"
          grosor={9.5}
          borde={13}
        />
        <Puntos
          d={trazo((p) => p.encaje === "para_ti" && p.score >= FONDO_CALIENTE)}
          clase="stroke-sol"
          grosor={12.5}
          borde={16}
        />
        <PuntoSenalado sitio={sitios[marcada]} />
        <PuntoSenalado sitio={sitios[senalada]} />
        {/* Lo que tu rango deja fuera se vela, sin esperar a la respuesta. */}
        <rect x="0" y="6" width={desde} height={LIENZO.alto} className="fill-rail opacity-60" />
        <rect x={hasta} y="6" width={LIENZO.ancho - hasta} height={LIENZO.alto} className="fill-rail opacity-60" />
      </svg>

      {previa &&
        AGUAS.map(({ clave, rotulo, y }) => (
          <Sitio key={clave} y={y} className="[&>span]:justify-end">
            <span
              className={cn("text-tf-meta mr-4 md:mr-7", clave === "caliente" ? "text-sol" : "text-rail-foreground")}
            >
              {rotulo}{" "}
              <span className="font-display tf-tnum text-tf-lede font-semibold">{previa.bandas?.[clave] ?? 0}</span>
            </span>
          </Sitio>
        ))}

      <CapaDePuntos
        sitios={sitios}
        preferido={(i) => puntos[i].encaje === "para_ti"}
        senalada={senalada}
        onSenalar={setSenalada}
        onElegir={onElegir && ((i) => onElegir(puntos[i].id_externo))}
      >
        {punto &&
          `${Math.round(punto.score)} puntos, ${punto.importe ? formatCompactCurrency(punto.importe) : "sin importe"}`}
      </CapaDePuntos>
    </div>
  );
}

const PULGARES = [
  { nombre: "Importe mínimo", campo: "importe_min", libre: "Sin mínimo", reposo: 0 },
  { nombre: "Importe máximo", campo: "importe_max", libre: "Sin máximo", reposo: 100 },
] as const;

/** El rango de importe, con el mismo eje que el mar que tiene encima. */
export function RangoDeImporte({ rango, onCambio }: { rango: Rango; onCambio: (rango: Rango) => void }) {
  const posiciones = PULGARES.map(({ campo, reposo }) => {
    const importe = rango[campo];
    return importe === null ? reposo : posicionDeImporte(importe);
  });

  const mover = (i: number, posicion: number) => {
    const { importe_min, importe_max } = rango;
    const { campo } = PULGARES[i];
    const nuevo = { importe_min, importe_max, [campo]: importeEnPosicion(posicion, campo) };
    if ((nuevo.importe_min ?? 0) < (nuevo.importe_max ?? Infinity)) onCambio(nuevo);
  };

  return (
    <SliderPrimitive.Root
      value={posiciones}
      min={0}
      max={100}
      step={0.01}
      onValueChange={(nuevas) => {
        // Solo el que se mueve: el otro conserva su importe exacto.
        const i = nuevas.findIndex((posicion, k) => Math.abs(posicion - posiciones[k]) > 0.005);
        if (i >= 0) mover(i, nuevas[i]);
      }}
      className="relative flex h-6 w-full touch-none items-center select-none"
    >
      <SliderPrimitive.Track className="bg-rail-line relative h-1 w-full grow rounded-full">
        <SliderPrimitive.Range className="bg-orilla absolute h-full rounded-full" />
      </SliderPrimitive.Track>
      {PULGARES.map(({ nombre, campo, libre }, i) => {
        const importe = rango[campo];
        const texto = importe === null ? libre : formatCompactCurrency(importe);
        const enElBorde = i === 0 ? posiciones[0] < 12 : posiciones[1] > 88;
        return (
          <SliderPrimitive.Thumb
            key={campo}
            aria-label={nombre}
            aria-valuetext={texto}
            onKeyDown={(e) => {
              const signo = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key] as 1 | -1 | undefined;
              if (!signo) return;
              // A saltos entre importes redondos: el paso de Radix serían centésimas de la escala.
              e.preventDefault();
              mover(i, posicionVecina(posiciones[i], signo));
            }}
            className="border-rail bg-rail-foreground focus-visible:ring-sol diana-tactil relative block size-6 cursor-grab rounded-full border-6 focus-visible:ring-2 focus-visible:outline-none active:cursor-grabbing"
          >
            <span
              aria-hidden="true"
              className={cn(
                "text-tf-meta text-rail-foreground tf-tnum pointer-events-none absolute top-5 font-semibold whitespace-nowrap",
                (i === 0) === enElBorde ? "-left-1" : "-right-1",
              )}
            >
              {texto}
            </span>
          </SliderPrimitive.Thumb>
        );
      })}
    </SliderPrimitive.Root>
  );
}
