"use client";

/** Las bajas de la criba y su límite, que comparten el dibujo a lo ancho y el estrecho. */

import { formatNumber } from "@/lib/utils";
import { xDeBaja, type Colocado, type Estado, type Limites, type MedidasEje } from "../_lib/bajas";
import type { DatoSector, Grano, Punto, Sector } from "../_lib/criba";
import { tantoPorCiento } from "../_lib/frases";
import { Carril, Deslizador } from "./deslizador";
import { Granos, Malla } from "./granos";

export interface PropsCriba {
  sectores: readonly DatoSector[];
  /** El que se pide; `null`, todos. */
  sector: Sector | null;
  /** Los que cumplen todo lo demás: los que caen por el embudo. */
  n: number;
  /** Las bajas, si se pide una. */
  bajas: { puntos: readonly Punto[]; cada: number; limites: Limites } | null;
  /** Es todavía el dibujo de la respuesta anterior. */
  deAntes: boolean;
  onSector: (sector: Sector | null) => void;
  /** Mueve el límite sin preguntar todavía. Sin él, no se puede mover. */
  onLimite: ((minimo: number) => void) | null;
  onSoltarLimite: (minimo: number) => void;
}

/** Lo que alcanza el límite que se mueve, en tanto por ciento. */
export const LIMITE = { min: 1, max: 60 };

/** Con pocos, se dice de quién es cada uno al pasar por encima. */
export const SE_SENALAN = 45;

const ESTADO: Record<Estado, string> = {
  cumple: "stroke-rail-foreground",
  duda: "stroke-sol",
  no: "stroke-orilla/55",
  sinDato: "stroke-rio-1",
};
const ESTADOS = Object.keys(ESTADO) as Estado[];

/** Un montón, en su sitio del dibujo. */
export const desplazar = (granos: readonly Grano[], cx: number, suelo: number) =>
  granos.map(({ x, y }) => ({ x: cx + x, y: suelo - y }));

export function Bajas({ puntos, lado }: { puntos: readonly Colocado[]; lado: number }) {
  return ESTADOS.map((estado) => (
    <Granos
      key={estado}
      granos={puntos.filter((p) => p.estado === estado)}
      grosor={lado >= 15 ? 11 : lado * 0.8}
      className={ESTADO[estado]}
    />
  ));
}

/** La malla de las bajas: cerrada donde no se pasa y abierta entre los límites. */
export function MallaDeBajas({ limites, eje, fin }: { limites: Limites; eje: MedidasEje; fin: number }) {
  const y = eje.malla;
  const desde = limites.min == null ? eje.x0 : xDeBaja(limites.min, eje);
  const hasta = limites.max == null ? fin : xDeBaja(limites.max, eje);
  // Si van las dos, la del máximo se queda por debajo del rótulo de la del mínimo.
  const guias = [
    ...(limites.min == null ? [] : [{ x: desde, alto: 80 }]),
    ...(limites.max == null ? [] : [{ x: hasta, alto: limites.min == null ? 80 : 56 }]),
  ];
  return (
    <>
      {guias.map(({ x, alto }) => (
        <path
          key={alto}
          d={`M${x} ${y - alto}V${y}`}
          className="stroke-rail-foreground"
          strokeWidth="1.5"
          strokeDasharray="2 5"
        />
      ))}
      <Malla d={`M${eje.x0} ${y}H${desde}M${hasta} ${y}H${fin}`} />
      <Malla d={`M${desde} ${y}H${hasta}`} abierta />
    </>
  );
}

export const diceLimite = ({ min, max }: Limites) =>
  min == null ? `Hasta el ${tantoPorCiento(max ?? 0)}` : `Desde el ${tantoPorCiento(min)}`;

export function LimiteDeBaja({
  eje,
  ancho,
  alto,
  limites,
  onLimite,
  onSoltarLimite,
}: {
  eje: MedidasEje;
  ancho: number;
  alto: number;
  limites: Limites;
  onLimite: (minimo: number) => void;
  onSoltarLimite: (minimo: number) => void;
}) {
  const limite = limites.min ?? 0;
  // Un mínimo por encima del máximo que también se pide no es una pregunta.
  const max = Math.min(LIMITE.max, Math.floor(limites.max ?? LIMITE.max));
  if (max <= LIMITE.min) return null;
  const [desde, hasta] = [xDeBaja(LIMITE.min, eje), xDeBaja(max, eje)];
  return (
    <Carril desde={desde / ancho} ancho={(hasta - desde) / ancho} y={eje.malla / alto}>
      <Deslizador
        etiqueta="Baja mínima"
        valor={limite}
        min={LIMITE.min}
        max={max}
        dice={`Desde el ${tantoPorCiento(limite)}`}
        onMover={onLimite}
        onSoltar={onSoltarLimite}
      />
    </Carril>
  );
}

/** El sector, en un desplegable: en estrecho no caben trece montones. */
export function SelectorDeSector({
  sectores,
  sector,
  total,
  onSector,
}: Pick<PropsCriba, "sectores" | "sector" | "onSector"> & { total: number }) {
  if (sectores.length < 2) return null;
  return (
    <select
      aria-label="Sector"
      value={sector ?? ""}
      onChange={(e) => onSector((e.target.value || null) as Sector | null)}
      className="border-rail-line bg-rail-foreground text-rail text-campo h-11 max-w-full rounded-md border px-3 font-medium"
    >
      <option value="">Todos los sectores, {formatNumber(total)}</option>
      {sectores.map(
        (s) =>
          s.sector && (
            <option key={s.sector} value={s.sector}>
              {s.nombre}, {formatNumber(s.contratos)}
            </option>
          ),
      )}
    </select>
  );
}
