import { cn, formatMonth } from "@/lib/utils";

import { meses } from "../../_lib/meses";
import { GROSOR, marcasDe, type Hecho, type Marca, type TipoHecho } from "../_lib/hechos";

/** El punto de cada tipo, en el filtro, el detalle y la lista: relleno si cierra, hueco si vence. */
export function MarcaHecho({ tipo }: { tipo: TipoHecho }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 12 12" className="size-3 flex-none">
      <circle
        cx="6"
        cy="6"
        r={tipo === "plazo" ? 5 : 4}
        strokeWidth="2"
        className={tipo === "plazo" ? "fill-primary stroke-primary" : "fill-card stroke-foreground"}
      />
    </svg>
  );
}

function MarcaLinea({ marca, elegida, onElegir }: { marca: Marca; elegida: boolean; onElegir: () => void }) {
  const x = `${marca.x}%`;
  const trazo = { x1: x, x2: x, y1: marca.desde, y2: marca.hasta, strokeLinecap: "round" as const };
  const deCierre = marca.tipo === "plazo";
  return (
    <g data-marca={marca.tipo} className="cursor-pointer" onClick={onElegir}>
      {/* Diana del clic, más ancha que el punto. */}
      <line {...trazo} strokeWidth="19" stroke="transparent" />
      <line
        {...trazo}
        strokeWidth={elegida ? GROSOR + 6 : GROSOR}
        className={deCierre ? "stroke-primary" : "stroke-foreground"}
      />
      {(!deCierre || elegida) && <line {...trazo} strokeWidth={elegida ? 6 : GROSOR - 4} className="stroke-card" />}
    </g>
  );
}

/**
 * Los doce meses que vienen, con un punto por cada plazo y por cada contrato que vence.
 *
 * El dibujo es para la vista y el ratón, y va oculto al lector de pantalla: lo mismo, con
 * su título y su importe, está en la lista de debajo, y `ProximosMeses` lo recorre con
 * «Anterior» y «Siguiente». Las coordenadas van en porcentaje y no en un `viewBox`: así el
 * punto sigue siendo redondo a cualquier ancho, sin medir la caja.
 */
export function LineaMeses({
  hechos,
  elegido,
  onElegir,
  ancha,
}: {
  hechos: readonly Hecho[];
  elegido: string | undefined;
  onElegir: (clave: string) => void;
  /** Cabe una columna por semana; en estrecho, una cada dos. */
  ancha: boolean;
}) {
  const alto = ancha ? 118 : 132;
  const diasPorColumna = ancha ? 7 : 14;
  const { marcas, agrupadas } = marcasDe(hechos, { diasPorColumna, alto });
  return (
    <>
      <svg aria-hidden="true" width="100%" height={alto + 20} className="block overflow-visible">
        {meses().map(({ clave, x }, i) => (
          <g key={clave}>
            <line x1={`${x}%`} x2={`${x}%`} y1="0" y2={alto} className="stroke-divider-subtle" />
            {/* El último puede caer en el borde, sin sitio para su nombre. */}
            {x < 95 && (
              <text
                x={`${x}%`}
                dx="4"
                y={alto + 16}
                className={cn("text-tf-micro fill-muted-foreground font-medium", i % 2 === 1 && "max-md:hidden")}
              >
                {formatMonth(clave)}
              </text>
            )}
          </g>
        ))}
        <line x1="0" x2="100%" y1={alto - 0.5} y2={alto - 0.5} className="stroke-border" />
        {marcas.map((marca) => (
          <MarcaLinea
            key={marca.hechos[0].clave}
            marca={marca}
            elegida={marca.hechos.some(({ clave }) => clave === elegido)}
            onElegir={() => onElegir(marca.hechos[0].clave)}
          />
        ))}
      </svg>
      {agrupadas && (
        <p className="text-tf-meta text-muted-foreground mt-1.5">
          Cada columna junta {ancha ? "una semana" : "dos semanas"}: cuanto más alta, más hay.
        </p>
      )}
    </>
  );
}
