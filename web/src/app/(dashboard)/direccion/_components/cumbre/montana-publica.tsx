/**
 * El año pasado según las adjudicaciones publicadas, apagado y de enero a
 * diciembre, con el objetivo de este encima. Es la escala con la que se decide
 * hasta dónde llegar cuando aún no hay nada propio que enseñar.
 */
import Link from "next/link";

import { medidas } from "@/lib/medidas";
import { formatCurrency } from "@/lib/utils";
import { diaYMes, dinero, fraccionDelAnio, rotulosDeMeses } from "../../_lib/cumbre";
import type { MontanaPublica as Montana } from "../../_lib/primer-dia";
import { Calendario, LineaObjetivo, px } from "./montana";

const CON_NOMBRE = 28;

function tono(posicion: number) {
  return `color-mix(in srgb, hsl(var(--cumbre-media)) ${Math.round(posicion * 28)}%, hsl(var(--cumbre-oferta)))`;
}

function Hoy({ hoy }: { hoy: string }) {
  const pasado = fraccionDelAnio(hoy);
  return (
    <div
      aria-hidden="true"
      className="bg-sol pointer-events-none absolute bottom-0 z-20 h-12 w-[3px]"
      ref={medidas({ left: `${(pasado * 100).toFixed(2)}%` })}
    >
      <span
        className={`bg-sol text-sol-foreground text-tf-body absolute top-0 flex h-6.5 items-center px-2.5 font-semibold whitespace-nowrap ${pasado > 0.5 ? "right-full rounded-l-sm" : "left-full rounded-r-sm"}`}
      >
        Hoy, {diaYMes(hoy)}
      </span>
    </div>
  );
}

export function MontanaPublica({
  montana,
  objetivo,
  hoy,
  anio,
}: {
  montana: Montana;
  objetivo: number | null;
  hoy: string | null;
  /** El año de la montaña, no el del objetivo. */
  anio: number;
}) {
  const { estratos, altoObjetivo, altoResto } = montana;
  const cima = Math.max(altoObjetivo ?? 0, montana.alto);
  return (
    <div
      className="relative h-[calc(var(--e)*var(--cima)+5rem)] overflow-hidden lg:absolute lg:inset-0 lg:h-auto"
      ref={medidas({ "--cima": `${cima}px` })}
    >
      <div className="absolute inset-x-0 top-0 bottom-7 lg:bottom-9">
        <div
          aria-hidden="true"
          className="bg-cumbre-base absolute inset-x-0 bottom-0"
          ref={medidas({ height: px(altoResto) })}
        />
        <ol aria-label={`Contratos que ganaste en ${anio}, del primero al último`}>
          {estratos.map(({ contrato, importe, inicio, suelo, alto }, i) => (
            <li
              key={contrato.licitacion_id}
              className="absolute right-0"
              ref={medidas({
                left: `${(inicio * 100).toFixed(2)}%`,
                bottom: px(suelo),
                height: `max(1px, ${px(alto)} - 2px)`,
              })}
            >
              <Link
                href={`/detalle?lic=${encodeURIComponent(contrato.licitacion_id)}`}
                aria-label={`${contrato.organo}, ${formatCurrency(importe)}, ${diaYMes(contrato.fecha)}`}
                className="text-foreground block h-full rounded-tl-sm hover:brightness-125 focus-visible:relative focus-visible:z-10 max-lg:pointer-events-none"
                ref={medidas({ background: tono(estratos.length > 1 ? i / (estratos.length - 1) : 0) })}
              >
                {alto >= CON_NOMBRE ? (
                  <span className="text-tf-body hidden h-full items-center gap-2 px-3 lg:flex">
                    <span className="min-w-0 truncate font-semibold">{contrato.organo}</span>
                    <span className="tf-tnum flex-none">{dinero(importe)}</span>
                  </span>
                ) : null}
              </Link>
            </li>
          ))}
        </ol>
        {altoObjetivo != null && objetivo != null ? <LineaObjetivo objetivo={objetivo} alto={altoObjetivo} /> : null}
        {hoy ? <Hoy hoy={hoy} /> : null}
      </div>
      <Calendario meses={hoy ? rotulosDeMeses(hoy, Math.max(fraccionDelAnio(hoy), 1 / 366) * 100) : []} />
    </div>
  );
}
