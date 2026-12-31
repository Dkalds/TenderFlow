import { Fragment } from "react";
import { formatNumber } from "@/lib/utils";
import { SEPARACION_ROTULO, type Rumbo } from "../_lib/carta";
import type { Plano } from "../_lib/plano";
import { ALTO_LINEA } from "../_lib/rotulos";
import { regla } from "../_lib/trazos";
import { cuantas } from "./ficha-cierres";
import { alPulsarTecla, CERCO } from "./marca";

const girar = ({ x, y, giro }: { x: number; y: number; giro: number }) => `translate(${x} ${y}) rotate(${giro})`;

/** «7 días 7 ene», escrito sobre su curva. */
export function RotulosDeDia({ rotulos }: { rotulos: Plano["rotulosDia"] }) {
  return (
    <g aria-hidden="true" textAnchor="middle" className="fill-rail-foreground" {...CERCO}>
      {rotulos.map((rotulo) => (
        <text key={rotulo.dia} transform={girar(rotulo)} y={4.5} className="text-tf-meta">
          <tspan className="font-semibold">{rotulo.dia} días</tspan>
          {rotulo.fecha && <tspan dx={8}>{rotulo.fecha}</tspan>}
        </text>
      ))}
    </g>
  );
}

export function RotuloHoy({
  rotulo,
  elegido,
  onElegir,
}: {
  rotulo: NonNullable<Plano["rotuloHoy"]>;
  elegido: boolean;
  onElegir: () => void;
}) {
  return (
    <g
      transform={girar(rotulo)}
      role="button"
      tabIndex={0}
      aria-pressed={elegido}
      onClick={onElegir}
      onKeyDown={alPulsarTecla(onElegir)}
      className="cursor-pointer outline-none hover:underline"
    >
      <text y={5} textAnchor="middle" className="fill-sol text-tf-body font-semibold">
        {rotulo.texto}
      </text>
    </g>
  );
}

/** «51 cierran del 8 al 12 de enero», junto a los días con más cierres. */
export function RotuloTramo({
  rotulo: { x, y, lado, lineas },
  cierran,
  elegido,
  onElegir,
}: {
  rotulo: NonNullable<Plano["rotuloTramo"]>;
  cierran: number;
  elegido: boolean;
  onElegir: () => void;
}) {
  const dx = lado === "abajo" ? 0 : lado === "izq" ? -SEPARACION_ROTULO : SEPARACION_ROTULO;
  const dy = lado === "abajo" ? 38 : 6 - (lineas.length * ALTO_LINEA) / 2;
  return (
    <g
      transform={`translate(${x + dx} ${y + dy})`}
      textAnchor={lado === "abajo" ? "middle" : lado === "izq" ? "end" : "start"}
      role="button"
      tabIndex={0}
      aria-pressed={elegido}
      onClick={onElegir}
      onKeyDown={alPulsarTecla(onElegir)}
      className="fill-foreground cursor-pointer outline-none"
      {...CERCO}
    >
      {/* Sin cerco: en SVG el subrayado no se puede separar de las letras, y el cerco lo taparía a trozos. */}
      <text stroke="none" className="font-display text-tf-lede underline">
        {cuantas(cierran)}
      </text>
      {lineas.map((linea, i) => (
        // El espacio entre líneas no se pinta: sin él, el lector de pantalla las lee pegadas.
        <Fragment key={i}>
          {" "}
          <text y={21 + i * ALTO_LINEA} className="fill-rail-foreground text-tf-body">
            {linea}
          </text>
        </Fragment>
      ))}
    </g>
  );
}

/** La cuenta de los días que quedan, sobre el propio mar: una raya por día. */
export function CuentaAtras({ rumbo, dias }: { rumbo: Rumbo; dias: number }) {
  const { desde, hasta, giro } = rumbo;
  return (
    <g aria-hidden="true">
      <path d={regla(rumbo, dias)} strokeWidth={1.5} className="stroke-foreground" />
      <text
        transform={girar({ x: (desde[0] + hasta[0]) / 2, y: (desde[1] + hasta[1]) / 2, giro })}
        y={-14}
        textAnchor="middle"
        className="font-display fill-foreground text-tf-lede"
      >
        {dias === 1 ? "1 día" : `${formatNumber(dias)} días`}
      </text>
    </g>
  );
}
