"use client";

import * as React from "react";

import { CIUDADES_AUTONOMAS, CONTORNOS_CCAA } from "@/components/charts/contornos-ccaa";
import { LeyendaMapa, MapaEspana, nombreEnMapa } from "@/components/charts/mapa-espana";
import { cn, formatNumber } from "@/lib/utils";

interface CcaaData {
  ccaa: string;
  value: number;
}

interface SpainMapProps {
  data: CcaaData[];
  metric?: string;
  /** Comunidades del ámbito, con cualquiera de sus grafías. */
  activas?: ReadonlySet<string>;
  onCcaaClick?: (ccaa: string) => void;
  textos?: typeof TEXTOS_FILTRO;
}

/** Lo que dice el mapa cuando pulsar una comunidad filtra la pantalla. */
const TEXTOS_FILTRO = {
  ayuda: "pulsa Intro para filtrar por ella. La misma información está en la tabla de comunidades.",
  accion: "Filtrar por esta comunidad",
  vacio: "sin datos",
};

const CENTROS = new Map([...CONTORNOS_CCAA, ...CIUDADES_AUTONOMAS].map((c) => [c.nombre, c]));

export const SpainMap = React.memo(function SpainMap({
  data,
  metric = "Valor",
  activas,
  onCcaaClick,
  textos = TEXTOS_FILTRO,
}: SpainMapProps) {
  const [senalada, setSenalada] = React.useState<string | null>(null);
  const ayudaId = React.useId();

  // Dos grafías de la misma comunidad suman. Al filtrar se manda la que trajo
  // el dato, no la del mapa: el ámbito compara con la columna tal cual.
  const { valores, enDato } = React.useMemo(() => {
    const valores = new Map<string, number>();
    const enDato = new Map<string, string>();
    for (const { ccaa, value } of data) {
      const nombre = nombreEnMapa(ccaa);
      valores.set(nombre, (valores.get(nombre) ?? 0) + value);
      if (!enDato.has(nombre)) enDato.set(nombre, ccaa);
    }
    return { valores, enDato };
  }, [data]);
  const enAmbito = new Set([...(activas ?? [])].map(nombreEnMapa));

  const centro = senalada ? CENTROS.get(senalada) : undefined;
  const valorSenalado = senalada ? valores.get(senalada) : undefined;

  return (
    <div
      role="region"
      aria-label={`Mapa de España por comunidad autónoma: ${metric}`}
      aria-describedby={onCcaaClick ? ayudaId : undefined}
      className="w-full"
    >
      {onCcaaClick && (
        <p id={ayudaId} className="sr-only">
          Cada comunidad es un botón: recórrelas con Tabulador y {textos.ayuda}
        </p>
      )}
      <div className="relative mx-auto max-w-[640px]">
        <MapaEspana
          valores={valores}
          resaltada={senalada}
          elegidas={enAmbito}
          region={(nombre, valor, dibujo) => {
            const comun = {
              onPointerEnter: () => setSenalada(nombre),
              onPointerLeave: () => setSenalada(null),
            };
            if (!onCcaaClick) {
              return (
                <g key={nombre} {...comun}>
                  {dibujo}
                </g>
              );
            }
            const original = enDato.get(nombre) ?? nombre;
            const filtrar = () => onCcaaClick(original);
            const activa = enAmbito.has(nombre);
            return (
              <g
                key={nombre}
                {...comun}
                role="button"
                tabIndex={0}
                aria-pressed={activa}
                aria-label={`${nombre}: ${metric} ${valor != null ? formatNumber(valor) : textos.vacio}. ${textos.accion}`}
                className={cn(
                  "cursor-pointer outline-none [&_circle]:transition-opacity [&_circle]:duration-150 [&_path]:transition-opacity [&_path]:duration-150",
                  // Con ámbito puesto se apaga el relleno de lo que queda fuera, no
                  // su cifra, que ahí ya no lleva detrás el tono de su clase.
                  activas &&
                    activas.size > 0 &&
                    !activa &&
                    "[&_text]:fill-foreground [&_circle]:opacity-35 [&_path]:opacity-35",
                )}
                onClick={filtrar}
                onKeyDown={(e) => {
                  if (e.key !== "Enter" && e.key !== " ") return;
                  e.preventDefault();
                  filtrar();
                }}
                onFocus={() => setSenalada(nombre)}
                onBlur={() => setSenalada(null)}
              >
                {dibujo}
              </g>
            );
          }}
        />
        {senalada && centro && (
          <div
            role="tooltip"
            className="border-border bg-popover text-popover-foreground text-tf-meta pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full rounded-md border px-2.5 py-1.5 whitespace-nowrap shadow-md"
            style={{ left: `${centro.x / 10}%`, top: `calc(${(centro.y / 840) * 100}% - 14px)` }}
          >
            <p className="font-semibold">{senalada}</p>
            <p className="tf-tnum">
              {metric}: {valorSenalado != null ? formatNumber(valorSenalado) : textos.vacio}
            </p>
          </div>
        )}
      </div>
      <div className="mt-2 flex justify-center">
        <LeyendaMapa valores={valores} titulo={metric} />
      </div>
    </div>
  );
});
