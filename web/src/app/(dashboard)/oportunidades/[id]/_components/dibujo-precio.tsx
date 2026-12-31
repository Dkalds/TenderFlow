import * as React from "react";
import { Sitio } from "@/components/console/sitio";
import type { CompetenciaEsperada } from "@/lib/api-types";
import { cn, formatCompactCurrency, formatCurrency, formatPercent } from "@/lib/utils";
import { masCercana, nombreDeParada, PRESUPUESTO_X, xDeBaja, type Parada } from "../_lib/precio";
import { eje, enX, enY, LIENZO } from "../_lib/rio-ficha";
import { Boya } from "./dibujo-fases";

/** Encima y debajo del agua, en su parte más ancha. */
const ENCIMA = eje(0) - 58;
const DEBAJO = eje(0) + 64;
/** Más cerca que esto, dos rótulos se pisan. */
const ROTULO = 132;

/** El presupuesto y tu coste, dentro del río: el agua acaba donde empiezas a perder. */
export function AguaPrecio({ presupuesto, costeX }: { presupuesto: number | null; costeX: number | null }) {
  const raya = (x: number, medio: number, clase: string, grosor: number) => (
    <line
      x1={x}
      x2={x}
      y1={eje(x) - medio}
      y2={eje(x) + medio}
      className={clase}
      strokeWidth={grosor}
      strokeLinecap="round"
      vectorEffect="non-scaling-stroke"
    />
  );
  return (
    <>
      {presupuesto != null ? raya(PRESUPUESTO_X, 53, "stroke-orilla", 8) : null}
      {costeX != null ? raya(costeX, 40, "stroke-rail-foreground", 3) : null}
    </>
  );
}

function Rotulo({
  x,
  y = DEBAJO,
  className,
  children,
}: {
  x: number;
  y?: number;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <Sitio x={enX(x)} y={enY(y)}>
      <span className={cn("text-tf-meta -translate-x-1/2 text-center leading-4 whitespace-nowrap", className)}>
        {children}
      </span>
    </Sitio>
  );
}

const Titulo = ({ children }: { children: React.ReactNode }) => (
  <strong className="text-tf-body text-rail-foreground block font-semibold">{children}</strong>
);

/** Quién suele ganar esto y con cuánta baja, donde no pise a la boya ni a otro. */
function rivalesConSitio(competencia: CompetenciaEsperada | undefined, boyaX: number, fondo: number) {
  const puestos: { nombre: string; baja: number; x: number }[] = [];
  for (const { nombre, baja_mediana_pct: baja } of competencia?.rivales.items ?? []) {
    if (baja == null || puestos.length === 3) continue;
    const x = xDeBaja(baja / 100, fondo);
    // El de la boya es solo una cifra: ocupa menos.
    const libre = Math.abs(boyaX - x) > 120 && puestos.every((rival) => Math.abs(rival.x - x) > ROTULO);
    if (libre && x > PRESUPUESTO_X + 24 && x < LIENZO.ancho - ROTULO / 2) puestos.push({ nombre, baja, x });
  }
  return puestos;
}

function contar(parada: Parada): string {
  const { precio_eur, baja, margen_eur: margen } = parada;
  return [
    `${nombreDeParada(parada)}: ${formatCurrency(precio_eur)}`,
    baja != null && `baja del ${formatPercent(baja * 100)}`,
    margen != null && `${margen < 0 ? "pierdes" : "ganas"} ${formatCurrency(Math.abs(margen))}`,
  ]
    .filter(Boolean)
    .join(", ");
}

/**
 * Los precios sobre el río. La boya solo se para donde la API da un precio: con
 * el ratón o el dedo se va a la más cercana, y con las flechas pasa de una a otra.
 */
export function DibujoPrecio({
  paradas,
  parada,
  elegir,
  fondo,
  presupuesto,
  mediana,
  coste,
  competencia,
}: {
  paradas: readonly Parada[];
  parada: Parada | undefined;
  elegir: (parada: Parada) => void;
  fondo: number;
  presupuesto: number | null;
  /** La bajada habitual, en tanto por uno. */
  mediana: number | null;
  coste: { total: number; x: number } | null;
  competencia: CompetenciaEsperada | undefined;
}) {
  const nombre = React.useId();
  const conSitio = paradas.flatMap((una) => (una.sitio == null ? [] : [{ una, x: xDeBaja(una.sitio, fondo) }]));
  const boya = conSitio.find(({ una }) => una === parada);
  const medianaX = mediana != null ? xDeBaja(mediana, fondo) : null;
  const juntos = coste != null && coste.x - PRESUPUESTO_X < ROTULO;

  const llevar = (evento: React.PointerEvent<HTMLElement>) => {
    if (evento.type === "pointermove" && evento.buttons === 0) return;
    const { left, width } = evento.currentTarget.getBoundingClientRect();
    const cerca = masCercana(paradas, ((evento.clientX - left) / width) * LIENZO.ancho, fondo);
    if (cerca && cerca !== parada) elegir(cerca);
  };

  return (
    <>
      <div aria-hidden="true">
        {presupuesto != null ? (
          <Rotulo
            x={PRESUPUESTO_X}
            className={cn(
              "text-rail-muted max-lg:-translate-x-1 max-lg:text-left",
              juntos && "max-lg:hidden lg:-translate-x-full lg:pr-2 lg:text-right",
            )}
          >
            <Titulo>Presupuesto</Titulo>
            {formatCompactCurrency(presupuesto)}
          </Rotulo>
        ) : null}
        {medianaX != null &&
        medianaX - PRESUPUESTO_X > ROTULO &&
        (coste == null || Math.abs(coste.x - medianaX) > ROTULO) ? (
          <Rotulo x={medianaX} className="text-rail-muted max-lg:hidden">
            <Titulo>Bajada habitual</Titulo>−{formatPercent(mediana! * 100)}
          </Rotulo>
        ) : null}
        {coste ? (
          <Rotulo x={coste.x} className={cn("text-rail-muted", juntos && "translate-x-0 pl-2 text-left")}>
            <Titulo>Tu coste</Titulo>
            {formatCompactCurrency(coste.total)}
          </Rotulo>
        ) : null}
        {boya ? (
          <Rotulo x={boya.x} y={ENCIMA} className="text-sol text-tf-body -translate-y-full font-semibold">
            {boya.una.baja != null
              ? `${boya.una.baja < 0 ? "+" : "−"}${formatPercent(Math.abs(boya.una.baja) * 100)}`
              : formatCompactCurrency(boya.una.precio_eur)}
          </Rotulo>
        ) : null}
        {rivalesConSitio(competencia, boya?.x ?? -LIENZO.ancho, fondo).map(({ nombre: quien, baja, x }) => (
          <span key={quien} className="max-lg:hidden">
            <Rotulo x={x} y={ENCIMA} className="text-rail-muted -translate-y-full">
              <strong className="text-rail-foreground block max-w-32 truncate font-semibold">{quien}</strong>−
              {formatPercent(baja)}
            </Rotulo>
            <Sitio x={enX(x)} y={enY(ENCIMA)}>
              <span className="bg-rail-muted h-4 w-px -translate-x-1/2" />
            </Sitio>
          </span>
        ))}
      </div>
      {conSitio.length > 0 ? (
        <fieldset onPointerDown={llevar} onPointerMove={llevar} className="absolute inset-0 touch-pan-y select-none">
          <legend className="sr-only">Precio que miras</legend>
          <span className="pointer-events-auto absolute inset-x-0 top-50 h-33 cursor-pointer" />
          {conSitio.map(({ una, x }) => (
            <Sitio key={una.clave} x={enX(x)} y={enY(eje(x))} className={una === parada ? "z-10" : undefined}>
              <label className="pointer-events-auto relative -mt-4 -ml-4 grid size-8 cursor-pointer place-items-center">
                <input
                  type="radio"
                  name={nombre}
                  checked={una === parada}
                  onChange={() => elegir(una)}
                  aria-label={contar(una)}
                  className="absolute inset-0 cursor-pointer appearance-none rounded-full"
                />
                {una === parada ? (
                  <Boya className="pointer-events-none translate-0" />
                ) : (
                  <span className="bg-rail-foreground ring-rail pointer-events-none size-2 rounded-full ring-2" />
                )}
              </label>
            </Sitio>
          ))}
        </fieldset>
      ) : null}
    </>
  );
}
