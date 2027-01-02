"use client";

/**
 * El detalle de un contrato propio en el inspector.
 *
 * Un contrato de la cartera es el único compromiso de la agenda en el que la
 * fecha que importa **no** es la que vence: es cuándo se espera que salga el
 * nuevo concurso, que con prórrogas cae meses después del fin efectivo. Por eso
 * se enseñan las dos: la del concurso con los casos en los que se apoya, y la de
 * fin con su origen — sólo una minoría de los contratos la trae publicada y el
 * resto se calcula con la duración, que no es lo mismo cuando de ahí sale cuándo
 * empezar a trabajar.
 *
 * Y por eso la fecha de fin **se puede corregir aquí**: quien ejecuta el
 * contrato sabe cuándo acaba mejor que una cuenta sobre la duración publicada.
 * Lo que se guarda queda como fecha puesta a mano, y así se enseña.
 */

import type { ReactNode } from "react";
import Link from "next/link";
import { EMPTY, formatCompactCurrency, formatDate, formatNumber } from "@/lib/utils";
import { buttonVariants } from "@/components/ui/button";
import { SectionTitle } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { FechaFinOrigenBadge } from "@/components/pursuits/fecha-fin-origen-badge";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { entreCuando, porQueEseMargen, seEspera } from "@/lib/relicitacion";
import { origenFechaFin } from "./agenda-texto";
import { FechaFinContrato } from "./fecha-fin-contrato";

function Dato({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-0.5">
      <dt className="text-muted-foreground flex-none">{label}</dt>
      <dd className="min-w-0 text-right">{children}</dd>
    </div>
  );
}

const ENLACE = buttonVariants({ variant: "outline", size: "sm" });

export function AgendaContrato({
  item,
  editable,
  guardandoFechaFin,
  onFijarFechaFin,
}: {
  item: PipelineAgendaItem;
  editable: boolean;
  guardandoFechaFin: boolean;
  onFijarFechaFin: (fecha: string, alGuardar: () => void) => void;
}) {
  const { relicitacion_licitacion_id: publicado, relicitacion_limite: limite } = item;
  const porQue = porQueEseMargen(item);

  return (
    <div>
      <SectionTitle>Contrato</SectionTitle>
      <dl className="text-tf-meta space-y-0.5">
        <Dato label="Fin efectivo">
          <span className="inline-flex items-center gap-1.5">
            {item.fecha_fin_efectiva ? formatDate(item.fecha_fin_efectiva) : EMPTY}
            <FechaFinOrigenBadge origen={item.fecha_fin_origen} />
          </span>
          {origenFechaFin(item.fecha_fin_origen) && (
            <span className="text-tf-micro text-muted-foreground block">{origenFechaFin(item.fecha_fin_origen)}</span>
          )}
        </Dato>
        <Dato label="Prórrogas aplicadas">
          <span className="tf-tnum">
            {item.prorrogas_aplicadas != null ? formatNumber(item.prorrogas_aplicadas) : EMPTY}
          </span>
        </Dato>
        <Dato label="Nuevo concurso">
          {publicado ? (
            <EnlaceFicha idExterno={publicado} className="text-primary font-medium underline underline-offset-4">
              Ya ha salido: ver el concurso
            </EnlaceFicha>
          ) : (
            (seEspera(item) ?? "Sin estimar")
          )}
          {(publicado ? limite : entreCuando(item)) && (
            <span className="text-tf-micro text-muted-foreground block">
              {publicado ? `último día para presentarse, ${formatDate(limite)}` : entreCuando(item)}
            </span>
          )}
        </Dato>
        <Dato label="Importe adjudicado">
          <span className="tf-tnum">{item.importe_eur != null ? formatCompactCurrency(item.importe_eur) : EMPTY}</span>
        </Dato>
      </dl>

      {porQue && (
        <p className="text-tf-micro text-muted-foreground mt-2 text-pretty">
          El nuevo concurso es una estimación. {porQue}
        </p>
      )}
      <p className="text-tf-micro text-muted-foreground mt-2">
        Las alertas de este contrato salen a 6, 3 y 1 mes del fin efectivo.
      </p>

      <div className="mt-2 flex flex-wrap gap-1.5">
        {editable && item.cartera_id != null && (
          <FechaFinContrato
            etiqueta={item.fecha_fin_efectiva ? "Cambiar la fecha de fin" : "Poner fecha de fin"}
            inicial={item.fecha_fin_efectiva}
            guardando={guardandoFechaFin}
            onGuardar={onFijarFechaFin}
          />
        )}
        {item.pursuit_id != null && (
          <Link href={`/oportunidades/${item.pursuit_id}`} className={ENLACE}>
            Oportunidad ganada
          </Link>
        )}
        {item.renovacion_pursuit_id != null && (
          <Link href={`/oportunidades/${item.renovacion_pursuit_id}`} className={ENLACE}>
            Renovación preparada
          </Link>
        )}
      </div>
    </div>
  );
}
