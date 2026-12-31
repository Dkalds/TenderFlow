"use client";

import * as React from "react";
import { cn, formatNumber } from "@/lib/utils";
import { conTramo, type Magnitud, type Tramo } from "../../_lib/en-plazo/filtros";
import {
  casillaDe,
  casillasDe,
  escalaDe,
  repartoDe,
  tramoEntre,
  tramoMovido,
  type Escala,
} from "../../_lib/en-plazo/repartos";
import { NOMBRE_COLUMNA, rotuloDia, tramoEnPalabras } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";

/** El dibujo va en un `viewBox` que se estira: solo importa la proporción. */
const ANCHO = 200;
const ALTO = 64;
/** Una sola licitación tiene que verse aunque al lado haya cien. */
const MINIMO = 4;

const alto = (n: number, maximo: number) => (n ? Math.max(MINIMO, (n / maximo) * (ALTO - 4)) : 0);

/** El perfil de unos recuentos, a escala lineal: pasa por el centro de cada tramo y cierra en la base. */
function silueta(valores: readonly number[], xs: readonly number[], maximo: number): string {
  const x = (i: number) => (((xs[i] + xs[i + 1]) / 2) * ANCHO).toFixed(1);
  const y = (i: number) => (ALTO - alto(valores[i], maximo)).toFixed(1);
  const fin = valores.length - 1;
  let d = `M0 ${ALTO}V${y(0)}H${x(0)}`;
  for (let i = 1; i <= fin; i += 1) {
    const medio = ((Number(x(i - 1)) + Number(x(i))) / 2).toFixed(1);
    d += `C${medio} ${y(i - 1)} ${medio} ${y(i)} ${x(i)} ${y(i)}`;
  }
  return `${d}H${(xs[fin + 1] * ANCHO).toFixed(1)}V${ALTO}Z`;
}

const pct = (x: number) => `${(x * 100).toFixed(2)}%`;

/** Un extremo del filtro: se arrastra con el dibujo y, con el teclado, tramo a tramo. */
function Tirador({
  x,
  puesto,
  nombre,
  valor,
  texto,
  topes,
  onMover,
}: {
  x: number;
  puesto: boolean;
  nombre: string;
  valor: number;
  texto: string;
  topes: readonly [number, number];
  onMover: (casilla: number) => void;
}) {
  return (
    <svg
      x={pct(x)}
      role="slider"
      tabIndex={0}
      aria-label={nombre}
      aria-valuemin={topes[0]}
      aria-valuemax={topes[1]}
      aria-valuenow={valor}
      aria-valuetext={texto}
      className="group cursor-ew-resize overflow-visible focus:outline-none"
      onKeyDown={(event) => {
        const paso = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, Home: -Infinity, End: Infinity }[
          event.key
        ];
        if (!paso) return;
        event.preventDefault();
        event.stopPropagation();
        const casilla = Math.max(topes[0], Math.min(topes[1], valor + paso));
        // En el tope no se mueve: aplicarlo redondearía lo que se hubiera escrito a mano.
        if (casilla !== valor) onMover(casilla);
      }}
    >
      <g className={cn("transition-opacity", !puesto && "opacity-45 group-focus-visible:opacity-100")}>
        <line y1="0" y2={ALTO} className="stroke-foreground" strokeWidth="1.5" />
        <rect
          x="-3.5"
          y={ALTO / 2 - 9}
          width="7"
          height="18"
          rx="3.5"
          className="fill-foreground group-focus-visible:stroke-ring group-focus-visible:stroke-[3px]"
        />
      </g>
    </svg>
  );
}

/** La casilla que hay bajo el puntero y en qué punto del dibujo cae, de 0 a 1. */
function bajoElPuntero({ xs }: Escala, event: React.PointerEvent<SVGSVGElement>) {
  const caja = event.currentTarget.getBoundingClientRect();
  const x = Math.max(0, Math.min(1, (event.clientX - caja.left) / (caja.width || 1)));
  const i = xs.findIndex((corte, n) => n > 0 && x < corte);
  return { x, ancho: caja.width || 1, i: i < 0 ? xs.length - 2 : i - 1 };
}

/**
 * Cuántas licitaciones hay por importe, cierre, Score o publicación, y el filtro encima:
 * se arrastra para acotar, se pulsa un tramo para quedarse con él. Detrás, en tenue, el
 * total; delante, lo que queda con los demás filtros.
 *
 * `holgado` es el del menú y el móvil: ahí el dedo mueve siempre el tirador más cercano.
 */
export function PerfilTramo({
  mesa,
  m,
  marca,
  holgado = false,
}: {
  mesa: Mesa;
  m: Magnitud;
  /** El valor de la licitación abierta, para situarla en el conjunto. */
  marca?: number | null;
  holgado?: boolean;
}) {
  const { todas, filas, filtros, estado, hoy, probar, filtrar } = mesa;
  const recorte = React.useId();
  const escala = React.useMemo(() => escalaDe(m, hoy, todas, (dia) => rotuloDia(dia, hoy)), [m, hoy, todas]);
  const { total, ahora } = React.useMemo(() => repartoDe(filas, filtros, m, escala), [filas, filtros, m, escala]);
  const [encima, setEncima] = React.useState<number | null>(null);
  /** El arrastre en curso: por qué casilla va, el filtro que deja cada una y el que quedaría al soltar. */
  const gesto = React.useRef<{ i: number; lleva: (i: number) => Tramo; deja: Tramo | null } | null>(null);

  const { xs, ejes, resto } = escala;
  const ultima = total.length - 1;
  const tramo = filtros.tramos[m];
  const elegidas = casillasDe(escala, tramo);
  const [a, b] = elegidas ?? [0, ultima];
  // El último tramo del cierre junta meses: se dibuja aparte para que no aplaste a los días.
  const seguidas = resto ? ultima : ultima + 1;
  const maximo = Math.max(1, ...total.slice(0, seguidas));
  const color = m === "score" ? "fill-cota-warm" : "fill-primary";
  const palabras = (cual: Tramo) => tramoEnPalabras(m, cual, hoy);
  const con = (cual: Tramo) => conTramo(estado.filtros, m, cual);

  const baja = (event: React.PointerEvent<SVGSVGElement>) => {
    if (event.button !== 0) return;
    const { x, ancho, i } = bajoElPuntero(escala, event);
    event.currentTarget.setPointerCapture(event.pointerId);
    const lejos = [xs[a], xs[b + 1]].map((extremo) => (elegidas ? Math.abs(x - extremo) * ancho : Infinity));
    const cerca = Math.min(...lejos) < 12;
    const tirador = elegidas && (holgado || cerca) ? (lejos[0] < lejos[1] ? 0 : 1) : null;
    const lleva = (j: number) => (tirador == null ? tramoEntre(escala, i, j) : tramoMovido(escala, tramo, tirador, j));
    // Soltar sin haber movido quita el único tramo elegido, y a un tirador lo deja donde estaba.
    const unico = elegidas != null && a === i && b === i;
    gesto.current = { i, lleva, deja: unico ? [null, null] : cerca ? null : lleva(i) };
    if (!unico && !cerca) probar(con(lleva(i)));
  };
  const mueve = (event: React.PointerEvent<SVGSVGElement>) => {
    const { i } = bajoElPuntero(escala, event);
    if (i !== encima) setEncima(i);
    if (!gesto.current || gesto.current.i === i) return;
    const { lleva } = gesto.current;
    gesto.current = { i, lleva, deja: lleva(i) };
    probar(con(lleva(i)));
  };
  const sube = () => {
    const deja = gesto.current?.deja;
    gesto.current = null;
    if (deja) filtrar(con(deja));
  };

  const capas = (clase: string) => (
    <>
      <svg viewBox={`0 0 ${ANCHO} ${ALTO}`} preserveAspectRatio="none" width="100%" height={ALTO}>
        <path d={silueta(ahora.slice(0, seguidas), xs, maximo)} className={clase} />
      </svg>
      {resto && total[ultima] > 0 && (
        <rect
          x={pct(xs[ultima] + 0.015)}
          y={ALTO - alto(ahora[ultima], total[ultima])}
          width={pct(1 - xs[ultima] - 0.015)}
          height={alto(ahora[ultima], total[ultima])}
          className={clase}
        />
      )}
    </>
  );

  return (
    <div className="min-w-0">
      <svg
        width="100%"
        height={ALTO}
        role="group"
        aria-label={`${NOMBRE_COLUMNA[m]}: ${palabras(tramo)}`}
        className="block cursor-crosshair touch-pan-y overflow-visible select-none"
        onPointerDown={baja}
        onPointerMove={mueve}
        onPointerUp={sube}
        onPointerCancel={() => {
          gesto.current = null;
          probar(null);
        }}
        onPointerLeave={() => setEncima(null)}
      >
        {/* Sin esto, el hueco sobre la silueta no recibe el puntero. */}
        <rect width="100%" height={ALTO} fill="transparent" />
        <svg viewBox={`0 0 ${ANCHO} ${ALTO}`} preserveAspectRatio="none" width="100%" height={ALTO}>
          <path d={silueta(total.slice(0, seguidas), xs, maximo)} className="fill-foreground/15" />
        </svg>
        {resto && total[ultima] > 0 && (
          <rect
            x={pct(xs[ultima] + 0.015)}
            y={ALTO - alto(1, 1)}
            width={pct(1 - xs[ultima] - 0.015)}
            height={alto(1, 1)}
            className="fill-foreground/15"
          />
        )}
        {elegidas ? (
          <>
            <clipPath id={recorte}>
              <rect x={pct(xs[a])} width={pct(xs[b + 1] - xs[a])} height={ALTO} />
            </clipPath>
            <g clipPath={`url(#${recorte})`}>{capas(color)}</g>
          </>
        ) : (
          capas(color)
        )}
        <line y1={ALTO} y2={ALTO} x2="100%" className="stroke-foreground/30" />
        {encima != null && (
          <rect
            x={pct(xs[encima])}
            width={pct(xs[encima + 1] - xs[encima])}
            height={ALTO}
            className="fill-foreground/15 pointer-events-none"
          />
        )}
        {marca != null && casillaDe(escala, marca) >= 0 && (
          <line
            x1={pct((xs[casillaDe(escala, marca)] + xs[casillaDe(escala, marca) + 1]) / 2)}
            x2={pct((xs[casillaDe(escala, marca)] + xs[casillaDe(escala, marca) + 1]) / 2)}
            y2={ALTO}
            strokeWidth="2"
            className="stroke-sol pointer-events-none"
          />
        )}
        <Tirador
          x={xs[a]}
          puesto={elegidas != null}
          nombre={`${NOMBRE_COLUMNA[m]}, desde`}
          valor={a}
          texto={palabras([tramo[0], null])}
          topes={[0, b]}
          onMover={(i) => filtrar(con(tramoMovido(escala, tramo, 0, i)))}
        />
        <Tirador
          x={xs[b + 1]}
          puesto={elegidas != null}
          nombre={`${NOMBRE_COLUMNA[m]}, hasta`}
          valor={b}
          texto={palabras([null, tramo[1]])}
          topes={[a, ultima]}
          onMover={(i) => filtrar(con(tramoMovido(escala, tramo, 1, i)))}
        />
      </svg>
      {/* La línea de abajo dice los cortes o, con el puntero encima, qué hay en ese tramo. */}
      <div aria-hidden="true" className="tf-tnum text-tf-micro text-muted-foreground @container relative mt-1 h-4">
        {encima != null ? (
          <p className="text-foreground truncate">
            <strong className="font-semibold">{formatNumber(ahora[encima])}</strong>{" "}
            {palabras(tramoEntre(escala, encima, encima))}
          </p>
        ) : (
          <svg width="100%" height="16" className="block overflow-visible">
            {ejes.map(({ x, rotulo }, i) => (
              <text
                key={rotulo}
                x={pct(x)}
                y="11"
                textAnchor={x < 0.05 ? "start" : x > 0.9 ? "end" : "middle"}
                // Con la columna estrecha, el que se montaría sobre el anterior sobra.
                className={cn("fill-current", i > 0 && x - ejes[i - 1].x < 0.35 && "@max-[9rem]:hidden")}
              >
                {rotulo}
              </text>
            ))}
          </svg>
        )}
      </div>
    </div>
  );
}
