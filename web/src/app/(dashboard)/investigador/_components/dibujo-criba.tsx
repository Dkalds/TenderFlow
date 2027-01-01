"use client";

/**
 * La criba de un listado, a lo ancho: un grano por contrato y un montón por sector; el elegido cae por
 * el embudo y, si se pide una baja, cada contrato queda en la suya, con los que cumplen debajo.
 *
 * Los montones cambian de sector y el límite se mueve sobre los contratos. Lo demás es dibujo:
 * lo que dice está en el titular, en los filtros y en las listas.
 */

import { useMemo, type ReactNode } from "react";
import { cn, formatNumber } from "@/lib/utils";
import { BAJA_TOPE, colocarEnEje, masCercano, xDeBaja, type Colocado, type MedidasEje } from "../_lib/bajas";
import { montonEn, ponerDunas } from "../_lib/criba";
import { contratos, tantoPorCiento } from "../_lib/frases";
import { Escala, Granos, Lienzo, Malla, Rotulo } from "./granos";
import { Bajas, desplazar, diceLimite, LimiteDeBaja, MallaDeBajas, SE_SENALAN, type PropsCriba } from "./limite-baja";

const ANCHO = 1292;
const ALTO = 446;
/** Las dos mallas: la de los sectores y la de las bajas. */
const Y1 = 214;
const Y2 = 372;
const FONDO = 443;
/** Hasta dónde llega el titular, que va encima del dibujo. */
const FIN_TITULAR = 620;
/** Lo que deja libre según dónde empieza el montón: el titular es más ancho que su frase. */
const techo = (x: number) => (x < 445 ? 42 : x < 560 ? 88 : 200);

const EJE: MedidasEje = {
  x0: 345,
  porPunto: 13.2,
  malla: Y2,
  fondo: FONDO,
  sitioMalla: 92,
  sitioFondo: 62,
  apartados: { sinBaja: 75, sinRebaja: 245, ancho: 150 },
  celdas: [
    { hasta: SE_SENALAN, lado: 15 },
    { hasta: 130, lado: 10 },
    { hasta: 350, lado: 6.6 },
    { hasta: 700, lado: 5 },
    { hasta: Infinity, lado: 4.4 },
  ],
};
const MARCAS = [10, 20, 30, 40, 50, 60];
/** Hacia dónde crece el rótulo de un contrato. */
const ABRE = { izquierda: "right-0 left-auto translate-x-0", derecha: "left-0 translate-x-0" };

const medidas = { ancho: ANCHO, alto: ALTO };

export function DibujoCriba({
  sectores,
  sector,
  n,
  bajas,
  deAntes,
  onSector,
  onLimite,
  onSoltarLimite,
  children,
}: PropsCriba & { /** El titular, encima. */ children: ReactNode }) {
  // Con un solo sector no hay nada que comparar: es el montón de la pregunta.
  const comparan = sectores.length > 1;
  const { cada, paso, dunas } = useMemo(
    () =>
      ponerDunas(
        comparan ? sectores : sectores.map((s) => ({ ...s, nombre: s.contratos === 1 ? "contrato" : "contratos" })),
        { ancho: ANCHO, suelo: Y1 - 4, paso: 5, esbeltez: 0.62, techo, derecha: FIN_TITULAR },
      ),
    [comparan, sectores],
  );
  const activa = comparan ? dunas.find((d) => sector !== null && d.dato.sector === sector) : dunas[0];
  const boca: [number, number] = activa
    ? [activa.cx - Math.max(22, activa.base / 2 + 7), activa.cx + Math.max(22, activa.base / 2 + 7)]
    : [0, ANCHO];

  const eje = useMemo(() => bajas && colocarEnEje(bajas.puntos, bajas.limites, EJE), [bajas]);
  // Sin baja que mirar, lo que cae se queda en un montón, debajo del suyo.
  const monton = useMemo(
    () => (bajas ? null : montonEn(n, { ancho: ANCHO, alto: FONDO - Y2 + 60, paso: n > 130 ? 5 : 9, esbeltez: 0.42 })),
    [bajas, n],
  );
  const cxMonton =
    monton && Math.min(ANCHO - 4 - monton.base / 2, Math.max(monton.base / 2 + 4, activa?.cx ?? ANCHO / 2));
  const fin =
    monton && cxMonton !== null ? [cxMonton - monton.base / 2 - 6, cxMonton + monton.base / 2 + 6] : [0, ANCHO];

  return (
    <Lienzo
      titular={children}
      sitioTitular="w-[37.5rem] max-w-[48%] pb-[21.5%]"
      deAntes={deAntes}
      className="aspect-[1292/446]"
    >
      <svg
        viewBox={`0 0 ${ANCHO} ${ALTO}`}
        aria-hidden="true"
        fill="none"
        className="absolute size-full overflow-visible"
      >
        {n > 0 && (
          <path
            d={`M${boca[0]} ${Y1}H${boca[1]}L${fin[1]} ${monton ? FONDO : Y2}H${fin[0]}Z`}
            className="fill-orilla"
            fillOpacity="0.08"
          />
        )}
        {dunas.map((d) => (
          <g key={d.dato.sector ?? "sin"}>
            <Granos
              granos={d.apagados}
              grosor={paso * 0.78}
              className={d === activa || !activa ? "stroke-orilla/60" : "stroke-rio-1"}
            />
            <Granos granos={d.encendidos} grosor={paso * 0.78} className="stroke-rail-foreground" />
          </g>
        ))}
        {activa && <Malla d={`M0 ${Y1}H${boca[0]}M${boca[1]} ${Y1}H${ANCHO}`} />}
        {monton && cxMonton !== null && n > 0 && (
          <Granos
            granos={desplazar(monton.resto, cxMonton, FONDO - monton.paso / 2)}
            grosor={monton.paso * 0.8}
            className="stroke-rail-foreground"
          />
        )}
        {bajas && eje && (
          <>
            <Malla d={`M0 ${Y2}H150M170 ${Y2}H320`} />
            <MallaDeBajas limites={bajas.limites} eje={EJE} fin={ANCHO} />
            <Bajas puntos={eje.puntos} lado={eje.lado} />
          </>
        )}
      </svg>

      <Escala cada={cada} className="text-rail-muted absolute top-0 right-0" />
      {monton && n > 0 && <Escala cada={monton.cada} className="text-rail-muted absolute right-0 bottom-0" />}

      <div role="group" aria-label="Contratos por sector">
        {dunas.map((d) => (
          <Rotulo key={d.dato.sector ?? "sin"} x={d.cx} y={Y1 + 3} {...medidas} className="-translate-x-1/2">
            <RotuloDuna
              rotulo={d.rotulo}
              cumplen={bajas ? d.dato.cumplen : undefined}
              dice={`${d.dato.nombre}: ${contratos(d.dato.contratos)}`}
              activa={comparan && d === activa}
              onElegir={
                comparan && d.dato.sector !== null ? () => onSector(d === activa ? null : d.dato.sector) : undefined
              }
            />
          </Rotulo>
        ))}
      </div>

      {bajas && eje && (
        <EjeDeBajas eje={eje.puntos} bajas={bajas} onLimite={onLimite} onSoltarLimite={onSoltarLimite} />
      )}
    </Lienzo>
  );
}

/** El pie de un montón. Pulsarlo pide solo ese sector; pulsar el que ya está, todos. */
function RotuloDuna({
  rotulo: [primera, ...resto],
  cumplen,
  dice,
  activa,
  onElegir,
}: {
  rotulo: string[];
  cumplen?: number;
  dice: string;
  activa: boolean;
  onElegir?: () => void;
}) {
  const [numero, ...nombre] = primera.split(" ");
  const conCumplen = cumplen ? `${formatNumber(cumplen)} ${cumplen === 1 ? "cumple" : "cumplen"}` : null;
  const texto = (
    <span className="text-tf-micro block text-center">
      <span className={cn("block rounded-sm px-1", activa && "bg-rail-foreground text-rail font-semibold")}>
        <span className="block">
          <strong className="font-semibold">{numero}</strong> {nombre.join(" ")}
        </span>
        {resto.map((linea) => (
          <span key={linea} className="block">
            {linea}
          </span>
        ))}
      </span>
      {conCumplen && <span className="text-orilla block">{conCumplen}</span>}
    </span>
  );
  if (!onElegir) return texto;
  return (
    <button
      type="button"
      onClick={onElegir}
      aria-pressed={activa}
      aria-label={conCumplen ? `${dice}, ${conCumplen}` : dice}
      // La diana incluye el montón, que es lo que se señala.
      className="focus-visible:ring-sol pointer-events-auto relative block cursor-pointer rounded-sm before:absolute before:inset-x-0 before:bottom-full before:h-16 focus-visible:ring-2 focus-visible:outline-none"
    >
      {texto}
    </button>
  );
}

function EjeDeBajas({
  eje,
  bajas: { puntos, cada, limites },
  onLimite,
  onSoltarLimite,
}: { eje: readonly Colocado[]; bajas: NonNullable<PropsCriba["bajas"]> } & Pick<
  PropsCriba,
  "onLimite" | "onSoltarLimite"
>) {
  const xLimite = xDeBaja(limites.min ?? limites.max ?? 0, EJE);
  const pocos = eje.length <= SE_SENALAN;
  const cercano = pocos && !eje.some((p) => p.estado === "cumple") ? masCercano(puntos, limites) : null;
  /** El más cercano se pasa: el rótulo del límite se va al otro lado. */
  const sePasa = eje.some((p) => p.punto === cercano && p.x > xLimite);
  /** Su rótulo se ve siempre: va por encima de los contratos de al lado, que si no taparía. */
  const despejado = (x: number) => Math.min(...eje.filter((p) => Math.abs(p.x - x) < 150).map((p) => p.y));
  return (
    <>
      {pocos &&
        eje.map(
          ({ punto, x, y }) =>
            punto.titulo && (
              <Rotulo
                key={punto.id_externo}
                x={x}
                y={punto === cercano ? despejado(x) : y}
                {...medidas}
                className="-translate-1/2"
              >
                <span
                  aria-hidden="true"
                  className="group pointer-events-auto relative block size-4 rounded-full hover:z-20"
                >
                  <span
                    className={cn(
                      "border-rail-line bg-rail text-tf-micro pointer-events-none absolute bottom-full left-1/2 mb-2 block w-max max-w-72 -translate-x-1/2 rounded-md border px-2.5 py-1.5 text-center",
                      punto !== cercano && "opacity-0 transition-opacity group-hover:opacity-100",
                      // El que se ve siempre se abre hacia el lado que no tiene el límite.
                      punto === cercano && x > 290 && (sePasa ? ABRE.derecha : ABRE.izquierda),
                      // En los extremos se saldría del dibujo.
                      x < 150 && ABRE.derecha,
                      x > ANCHO - 150 && ABRE.izquierda,
                    )}
                  >
                    <strong className="block font-semibold">
                      {punto.baja_pct == null ? "Sin baja publicada" : tantoPorCiento(punto.baja_pct)}
                    </strong>
                    <span className="block truncate">{punto.titulo}</span>
                  </span>
                </span>
              </Rotulo>
            ),
        )}
      <div aria-hidden="true" className="text-tf-micro">
        <Rotulo x={75} y={386} {...medidas} className="-translate-x-1/2">
          Sin baja publicada
        </Rotulo>
        <Rotulo x={245} y={386} {...medidas} className="-translate-x-1/2">
          Sin rebaja
        </Rotulo>
        {MARCAS.map((marca) => (
          <Rotulo key={marca} x={xDeBaja(marca, EJE)} y={386} {...medidas} className="-translate-x-1/2">
            {tantoPorCiento(marca)}
          </Rotulo>
        ))}
        <Rotulo x={ANCHO} y={386} {...medidas} className="-translate-x-full">
          {tantoPorCiento(BAJA_TOPE)} o más
        </Rotulo>
      </div>
      {/* Por debajo de los nombres de los sectores, que en estrecho ocupan más líneas. */}
      <Rotulo
        x={xLimite}
        y={Y2 - 82}
        {...medidas}
        className={cn("font-display text-tf-lede", sePasa ? "-ml-2.5 -translate-x-full" : "ml-2.5")}
      >
        <span aria-hidden="true">{diceLimite(limites)}</span>
      </Rotulo>
      <Escala cada={cada} className="text-rail-muted absolute right-0 bottom-0" />
      {onLimite && (
        <LimiteDeBaja eje={EJE} {...medidas} limites={limites} onLimite={onLimite} onSoltarLimite={onSoltarLimite} />
      )}
    </>
  );
}
