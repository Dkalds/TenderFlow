"use client";

/** Lo que vence, mes a mes: una burbuja por contrato, con su importe de tamaño. Lo que se pide cae de la malla. */

import { useMemo, type ReactNode } from "react";
import { cn, formatCompactCurrency, formatFechaExpediente } from "@/lib/utils";
import { posarCabiendo } from "../_lib/burbujas";
import type { Punto } from "../_lib/criba";
import type { Ficha } from "../_lib/ficha";
import { enVentana, hastaCuando, masMeses, mesesEntre, posicionDia, ultimoDia, type MesDibujado } from "../_lib/meses";
import { Carril, Deslizador } from "./deslizador";
import { Lienzo, Malla, Rotulo } from "./granos";

/** Lo que cambia entre el dibujo a lo ancho y el estrecho. */
interface Medidas {
  ancho: number;
  alto: number;
  malla: number;
  radio: number;
  /** Hasta dónde se puede subir en `x`. */
  techo: (x: number) => number;
}

const GRANDE: Medidas = {
  ancho: 1292,
  alto: 306,
  malla: 226,
  radio: 38,
  // A la izquierda está el titular, y debajo su frase.
  techo: (x) => (x < 470 ? 166 : x < 600 ? 100 : 12),
};
const ESTRECHO: Medidas = { ancho: 400, alto: 208, malla: 128, radio: 24, techo: () => 22 };

/** Por debajo, el importe no cabe dentro. */
const RADIO_ROTULO = 20;
/** Lo más lejos que llega el límite que se mueve. */
const MAX_MESES = 12;

export interface PropsVencen {
  puntos: readonly Punto[];
  meses: readonly MesDibujado[];
  /** Las fechas que se piden, o las que se están moviendo. */
  ventana: Pick<Ficha, "vence_desde" | "vence_hasta">;
  hoy: string;
  /** Es todavía el dibujo de la respuesta anterior. */
  deAntes: boolean;
  marcados: ReadonlySet<string>;
  /** Mueve el límite sin preguntar todavía. */
  onHasta: (hasta: string) => void;
  onSoltarHasta: (hasta: string) => void;
}

export function DibujoVencen({
  grande = false,
  puntos,
  meses,
  ventana,
  hoy,
  deAntes,
  marcados,
  onHasta,
  onSoltarHasta,
  children,
}: PropsVencen & { grande?: boolean; /** El titular, encima. */ children?: ReactNode }) {
  const medidas = grande ? GRANDE : ESTRECHO;
  const { ancho, alto, malla } = medidas;
  const primero = meses[0].mes;
  const porMes = ancho / meses.length;
  const { vence_desde: desde, vence_hasta: hasta } = ventana;
  const acota = Boolean(desde || hasta);
  /** El borde de un día: la ventana empieza con el primero y acaba con el último. */
  const borde = (dia: string, parte: number) => Math.min(ancho, Math.max(0, posicionDia(dia, primero, parte) * porMes));
  const [x1, x2] = [desde ? borde(desde, 0) : 0, hasta ? borde(hasta, 1) : ancho];

  const burbujas = useMemo(() => {
    const ventanaDe = { vence_desde: desde, vence_hasta: hasta };
    const cosas = puntos.flatMap((punto) => {
      if (!punto.vence) return [];
      const x = posicionDia(punto.vence, primero) * porMes;
      const dentro = enVentana(punto.vence, ventanaDe);
      const [izquierda, derecha] = dentro ? [x1, x2] : x < x1 ? [0, x1] : [x2, ancho];
      return [{ dato: { punto, dentro }, x, desde: izquierda, hasta: derecha, importe: punto.importe ?? 0 }];
    });
    const suelo = (dentro: boolean) => (dentro ? alto - 1 : malla - 2);
    const puestas = posarCabiendo(cosas, {
      radioMaximo: medidas.radio,
      cabe: ({ dato, x, y, r }) => suelo(dato.dentro) - y - r >= medidas.techo(x - r),
      desvio: 27,
      salto: 3,
      coste: 0.55,
    });
    return puestas.map(({ dato, x, y, r }) => ({ ...dato, x, r, y: suelo(dato.dentro) - y }));
  }, [puntos, desde, hasta, primero, porMes, x1, x2, ancho, alto, malla, medidas]);

  const mesHoy = mesesEntre(primero, hoy);
  const tope = Math.min(MAX_MESES, meses.length - 1 - mesHoy);
  // Antes de la primera fecha que se pide no hay nada que preguntar.
  const minimo = desde ? Math.max(0, mesesEntre(hoy, desde)) : 0;
  /** El carril coge ese mes entero, que la última fecha puede caer a la mitad; no baja de su último día. */
  const inicio = minimo - 1;
  const posicion = hasta ? posicionDia(hasta, hoy, 1) - 1 : null;
  const seMueve =
    posicion !== null && posicion > inicio && posicion <= tope && tope - minimo > 1 && mesHoy + minimo >= 0;
  const diaDe = (mes: number) => ultimoDia(masMeses(hoy, Math.max(minimo, mes)));
  const diceHasta = hasta ? hastaCuando(hasta, hoy) : "";
  const xHoy = posicionDia(hoy, primero) * porMes;
  const rotulo = { ancho, alto };

  return (
    <Lienzo
      titular={children}
      sitioTitular="w-[37.5rem] max-w-[48%] pb-[12%]"
      deAntes={deAntes}
      className={grande ? "aspect-[1292/306]" : "aspect-[400/208]"}
    >
      <svg
        viewBox={`0 0 ${ancho} ${alto}`}
        aria-hidden="true"
        fill="none"
        className="absolute size-full overflow-visible"
      >
        {acota ? (
          <>
            <path d={`M${x1} ${malla}H${x2}V${alto}H${x1}Z`} className="fill-orilla" fillOpacity="0.08" />
            <Malla d={`M0 ${malla}H${x1}M${x2} ${malla}H${ancho}`} />
          </>
        ) : (
          <Malla d={`M0 ${alto - 1}H${ancho}`} />
        )}
        {xHoy >= 0 && xHoy <= ancho && (
          <path d={`M${xHoy} ${malla - (grande ? 76 : 104)}V${alto}`} className="stroke-sol" strokeWidth="2" />
        )}
        {burbujas.map(({ punto, dentro, x, y, r }) => (
          <circle
            key={punto.id_externo}
            cx={x}
            cy={y}
            r={r}
            className={cn(
              punto.duda ? "fill-sol" : dentro ? "fill-orilla" : "fill-rio-1",
              marcados.has(punto.id_externo) && "stroke-rail-foreground",
            )}
            strokeWidth="2"
          >
            {punto.titulo && punto.vence && (
              <title>
                {`${punto.titulo}. ${formatCompactCurrency(punto.importe)}, vence el ${formatFechaExpediente(punto.vence)}`}
              </title>
            )}
          </circle>
        ))}
      </svg>
      <div aria-hidden="true" className="text-tf-micro font-semibold">
        {xHoy >= 0 && xHoy <= ancho && (
          <Rotulo x={xHoy} y={malla - (grande ? 42 : 104)} {...rotulo} className="text-sol ml-1.5">
            Hoy
          </Rotulo>
        )}
        {burbujas.map(
          ({ punto, dentro, x, y, r }) =>
            r >= RADIO_ROTULO && (
              <Rotulo
                key={punto.id_externo}
                x={x}
                y={y}
                {...rotulo}
                className={cn("-translate-1/2", (dentro || punto.duda) && "text-rail")}
              >
                {formatCompactCurrency(punto.importe).replace(/\s*€$/, "")}
              </Rotulo>
            ),
        )}
      </div>
      {seMueve && (
        <>
          <Rotulo
            x={x2}
            // Por encima de las burbujas, menos a la izquierda, donde está el titular.
            y={malla - (!grande ? 126 : x2 > 620 ? 100 : 54)}
            {...rotulo}
            className={cn("font-display text-tf-lede", x2 > ancho * 0.8 ? "-ml-2.5 -translate-x-full" : "ml-2.5")}
          >
            <span aria-hidden="true">{diceHasta}</span>
          </Rotulo>
          <Carril desde={(mesHoy + minimo) / meses.length} ancho={(tope - inicio) / meses.length} y={malla / alto}>
            <Deslizador
              etiqueta="Hasta qué mes"
              valor={posicion}
              min={inicio}
              max={tope}
              dice={diceHasta}
              onMover={(mes) => onHasta(diaDe(mes))}
              onSoltar={(mes) => onSoltarHasta(diaDe(mes))}
            />
          </Carril>
        </>
      )}
    </Lienzo>
  );
}
