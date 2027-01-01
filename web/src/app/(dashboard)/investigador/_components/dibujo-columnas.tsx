"use client";

/** Quién tiene más: una columna de puntos por nombre o, si se mide en dinero, una burbuja. */

import { useMemo, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { ponerColumnas, ponerEnFila } from "../_lib/burbujas";
import { Escala, Franja, Granos, Lienzo, Malla } from "./granos";

const ANCHO = 1292;
const ALTO = 330;
const SUELO = 286;
/** Lo que ocupa el titular, en su lado. Por la derecha lleva dos nombres y es más ancho. */
const TITULAR = 590;
const TITULAR_DERECHA = 810;
/** Lo que puede subir lo que queda debajo del titular. */
const BAJO_TITULAR = 145;
const MAX_COLUMNA = 230;
const RESTO = 220;
/** De más, cada columna queda sin sitio para su nombre. */
export const MAX_COLUMNAS = 12;

export interface Columna {
  clave: string;
  nombre: string;
  /** Debajo del nombre. */
  cifra: string;
  /** Lo que oye quien no ve el dibujo. */
  dice: string;
  contratos: number;
  importe: number | null;
}

export function DibujoColumnas({
  columnas,
  enDinero = false,
  resto = null,
  titular,
  elegida,
  onElegir,
  children,
}: {
  columnas: readonly Columna[];
  enDinero?: boolean;
  /** Los que no tienen columna propia, juntos. */
  resto?: Pick<Columna, "nombre" | "cifra" | "contratos"> | null;
  /** En qué lado va el titular. Por la izquierda, las pocas que haya se apartan de él. */
  titular: "izquierda" | "derecha";
  elegida: string | null;
  onElegir: (clave: string) => void;
  /** El titular. */
  children: ReactNode;
}) {
  const aUnLado = titular === "izquierda" && columnas.length <= 6;
  const x0 = aUnLado ? TITULAR : 0;
  const cabe = ANCHO - x0 - (resto ? RESTO : 0);
  const paso = Math.min(MAX_COLUMNA, cabe / columnas.length);

  const { cada, lado, dibujadas, delResto } = useMemo(() => {
    const techo = (izquierda: number, derecha: number) =>
      !aUnLado && (titular === "derecha" ? derecha > ANCHO - TITULAR_DERECHA : izquierda < TITULAR)
        ? BAJO_TITULAR
        : SUELO - 24;
    if (enDinero) {
      const puestas = ponerEnFila(
        columnas.map((c) => c.importe ?? 0),
        { ancho: cabe, minimo: paso, techo: (izquierda) => techo(izquierda, izquierda) },
      );
      return {
        cada: 1,
        lado: 0,
        delResto: [],
        dibujadas: columnas.map((columna, i) => {
          const { cx, r } = puestas[i];
          const w = Math.max(paso, 2 * r + 6);
          return { columna, x: x0 + cx - w / 2, w, cx: x0 + cx, r, granos: [] };
        }),
      };
    }
    const huecos = columnas.map((_, i) => {
      const x = x0 + i * paso;
      return { cx: x + paso / 2, ancho: paso - 8, alto: techo(x, x + paso) };
    });
    const puestas = ponerColumnas(
      [...columnas, ...(resto ? [resto] : [])].map((c) => c.contratos),
      [...huecos, { cx: ANCHO - RESTO / 2, ancho: RESTO - 4, alto: BAJO_TITULAR - 8 }],
      SUELO - 2,
    );
    return {
      cada: puestas.cada,
      lado: puestas.lado,
      delResto: puestas.columnas[columnas.length] ?? [],
      dibujadas: columnas.map((columna, i) => ({
        columna,
        x: x0 + i * paso,
        w: paso,
        cx: huecos[i].cx,
        r: 0,
        granos: puestas.columnas[i],
      })),
    };
  }, [columnas, enDinero, resto, titular, aUnLado, x0, cabe, paso]);

  return (
    <Lienzo
      titular={children}
      sitioTitular={
        titular === "derecha" ? "w-[62%] justify-self-end text-right [&_p]:ml-auto" : "w-[40rem] max-w-[44%]"
      }
      className="aspect-[1292/330]"
    >
      <svg
        viewBox={`0 0 ${ANCHO} ${ALTO}`}
        aria-hidden="true"
        fill="none"
        className="absolute size-full overflow-visible"
      >
        {dibujadas.map(({ columna, cx, r, granos }) => {
          const activa = columna.clave === elegida;
          return enDinero ? (
            <circle
              key={columna.clave}
              cx={cx}
              cy={SUELO - 2 - r}
              r={r}
              className={activa ? "fill-rail-foreground" : "fill-orilla/55"}
            />
          ) : (
            <Granos
              key={columna.clave}
              granos={granos}
              grosor={lado * 0.92}
              className={activa ? "stroke-rail-foreground" : "stroke-orilla/55"}
            />
          );
        })}
        <Granos granos={delResto} grosor={lado * 0.92} className="stroke-rio-1" />
        <Malla d={`M${x0} ${SUELO}H${ANCHO}`} />
      </svg>

      <Escala
        cada={cada}
        className={cn("text-rail-muted absolute top-0", titular === "derecha" ? "left-0" : "right-0")}
      />

      {dibujadas.map(({ columna: { clave, nombre, cifra, dice }, x, w }) => (
        <Franja key={clave} x={x} w={w} ancho={ANCHO}>
          <button
            type="button"
            onClick={() => onElegir(clave)}
            aria-pressed={clave === elegida}
            aria-label={dice}
            className="focus-visible:ring-sol pointer-events-auto flex size-full cursor-pointer flex-col justify-end rounded-sm px-0.5 focus-visible:ring-2 focus-visible:outline-none"
          >
            <Pie nombre={nombre} cifra={cifra} activo={clave === elegida} />
          </button>
        </Franja>
      ))}
      {resto && (
        <Franja x={ANCHO - RESTO} w={RESTO} ancho={ANCHO}>
          <div className="flex size-full flex-col justify-end">
            <Pie {...resto} />
          </div>
        </Franja>
      )}
    </Lienzo>
  );
}

function Pie({ nombre, cifra, activo = false }: { nombre: string; cifra: string; activo?: boolean }) {
  return (
    <span className="text-tf-micro flex h-10 flex-none flex-col items-center text-center">
      <span
        className={cn("max-w-full truncate rounded-sm px-1", activo && "bg-rail-foreground text-rail font-semibold")}
      >
        {nombre}
      </span>
      <strong className="tf-tnum font-semibold">{cifra}</strong>
    </span>
  );
}
