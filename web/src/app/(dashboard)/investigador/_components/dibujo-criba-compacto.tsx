"use client";

/** La criba en estrecho: un solo montón, con los del sector encendidos, y debajo el eje de las bajas. */

import { useMemo } from "react";
import { cn } from "@/lib/utils";
import { colocarEnEje, xDeBaja, type MedidasEje } from "../_lib/bajas";
import { montonEn } from "../_lib/criba";
import { tantoPorCiento } from "../_lib/frases";
import { Escala, Granos, Malla, Rotulo } from "./granos";
import {
  Bajas,
  desplazar,
  diceLimite,
  LimiteDeBaja,
  MallaDeBajas,
  SE_SENALAN,
  SelectorDeSector,
  type PropsCriba,
} from "./limite-baja";
import { ATENUADO_SOLO } from "./sobre-banda";

const ANCHO = 362;
/** Las dos mallas: la del montón y la de las bajas. */
const Y1 = 126;
const Y2 = 262;
const ALTO = 308;
const EJE: MedidasEje = {
  x0: 8,
  porPunto: 4.95,
  malla: Y2,
  fondo: ALTO - 2,
  sitioMalla: 56,
  sitioFondo: 34,
  celdas: [
    { hasta: SE_SENALAN, lado: 11 },
    { hasta: 130, lado: 7 },
    { hasta: 350, lado: 4.6 },
    { hasta: Infinity, lado: 3.6 },
  ],
};
const MARCAS = [0, 20, 40, 60];

export function DibujoCribaCompacto({
  sectores,
  sector,
  n,
  bajas,
  deAntes,
  onSector,
  onLimite,
  onSoltarLimite,
}: PropsCriba) {
  const total = sectores.reduce((suma, s) => suma + s.contratos, 0);
  const elegido = sector !== null && sectores.some((s) => s.sector === sector);
  const monton = useMemo(
    () => montonEn(total, { ancho: ANCHO - 6, alto: Y1 - 4, paso: 6, esbeltez: 0.45, senalados: elegido ? n : total }),
    [total, n, elegido],
  );
  const eje = useMemo(() => bajas && colocarEnEje(bajas.puntos, bajas.limites, EJE), [bajas]);
  const medio = ANCHO / 2;
  const boca = Math.max(12, monton.baseSenalada / 2 + 5);
  const medidas = { ancho: ANCHO, alto: bajas ? ALTO : Y1 + 6 };
  const limite = bajas ? (bajas.limites.min ?? bajas.limites.max ?? 0) : 0;
  const selector = (
    <SelectorDeSector sectores={sectores} sector={elegido ? sector : null} total={total} onSector={onSector} />
  );
  return (
    <div aria-busy={deAntes} className={cn("mx-auto w-full max-w-120", ATENUADO_SOLO)}>
      <div className="relative">
        <svg
          viewBox={`0 0 ${ANCHO} ${medidas.alto}`}
          aria-hidden="true"
          fill="none"
          className="block w-full overflow-visible"
        >
          <Granos granos={desplazar(monton.resto, medio, Y1 - 4)} grosor={monton.paso * 0.8} className="stroke-rio-1" />
          <Granos
            granos={desplazar(monton.centro, medio, Y1 - 4)}
            grosor={monton.paso * 0.8}
            className={elegido ? "stroke-rail-foreground" : "stroke-orilla/60"}
          />
          {bajas && eje ? (
            <>
              <path
                d={`M${medio - boca} ${Y1}H${medio + boca}L${ANCHO} ${Y2}H0Z`}
                className="fill-orilla"
                fillOpacity="0.08"
              />
              <Malla d={`M0 ${Y1}H${medio - boca}M${medio + boca} ${Y1}H${ANCHO}`} />
              <MallaDeBajas limites={bajas.limites} eje={EJE} fin={ANCHO} />
              <Bajas puntos={eje.puntos} lado={eje.lado} />
            </>
          ) : (
            <Malla d={`M0 ${Y1}H${ANCHO}`} />
          )}
        </svg>
        {bajas && (
          <>
            <div aria-hidden="true" className="text-tf-micro">
              {MARCAS.map((marca) => (
                <Rotulo
                  key={marca}
                  x={xDeBaja(marca, EJE)}
                  y={Y2 + 17}
                  {...medidas}
                  className={cn(marca > 0 && "-translate-x-1/2")}
                >
                  {tantoPorCiento(marca)}
                </Rotulo>
              ))}
            </div>
            <Rotulo x={xDeBaja(limite, EJE)} y={Y2 - 72} {...medidas} className="text-tf-body ml-2 font-semibold">
              <span aria-hidden="true">{diceLimite(bajas.limites)}</span>
            </Rotulo>
            {onLimite && (
              <LimiteDeBaja
                eje={EJE}
                {...medidas}
                limites={bajas.limites}
                onLimite={onLimite}
                onSoltarLimite={onSoltarLimite}
              />
            )}
            <div className="absolute inset-x-0 top-[43%] z-20 flex justify-center">{selector}</div>
          </>
        )}
      </div>
      {!bajas && <div className="mt-2 flex justify-center">{selector}</div>}
      <div className="text-rail-muted mt-2 text-center">
        {bajas && bajas.cada !== monton.cada ? (
          <>
            <Escala cada={monton.cada} donde="Arriba" />
            <Escala cada={bajas.cada} donde="Abajo" />
          </>
        ) : (
          <Escala cada={monton.cada} />
        )}
      </div>
    </div>
  );
}
