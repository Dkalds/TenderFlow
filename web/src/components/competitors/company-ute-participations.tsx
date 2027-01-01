"use client";

import Link from "next/link";

import { Aviso } from "@/components/console/panel";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";

import { PAPEL, Seccion } from "@/app/(dashboard)/competencia/_components/competidores/piezas";

import type { CompanyUteParticipation } from "./company-profile-types";

/**
 * Participaciones en UTE del dossier de competidor.
 *
 * El backend devuelve estas filas fuera de `totales`/`posicion_mercado` a
 * propósito: lo adjudicado a la UTE ya se contabiliza bajo la UTE, que es una
 * empresa propia del maestro. La sección existe para que ese volumen deje de
 * ser invisible, pero toda la copy está escrita para impedir la lectura
 * equivocada: son importes **adicionales**, nunca un desglose de los totales
 * de arriba, y sumarlos duplicaría el dinero.
 */
export function CompanyUteParticipations({
  participations,
  companyName,
}: {
  participations: readonly CompanyUteParticipation[];
  companyName: string;
}) {
  if (!participations.length) return null;

  return (
    <Seccion
      titulo={
        participations.length === 1 ? "Participa en una UTE" : `Participa en ${formatNumber(participations.length)} UTE`
      }
      nota="Cada UTE es una empresa propia del registro y lo adjudicado va a su nombre."
    >
      <div className={cn(PAPEL, "overflow-hidden")}>
        <Aviso tone="warning" role="note" variant="banda" title="Importes adicionales, no un desglose de los totales">
          Nada de lo que aparece aquí está incluido en el importe adjudicado, los contratos ni la cuota de {companyName}
          : el mercado ya lo contabiliza bajo la UTE. Añadirlo a las cifras de arriba contaría el mismo dinero dos
          veces.
        </Aviso>
        <ul className="divide-divider divide-y">
          {participations.map((participation) => (
            <li
              key={participation.ute_empresa_id}
              className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-0.5 px-5 py-3"
            >
              <Link
                href={`/competencia/empresa/${participation.ute_empresa_id}`}
                className="decoration-muted-foreground/60 hover:decoration-foreground font-medium underline underline-offset-4 transition-colors"
              >
                {participation.ute_nombre}
              </Link>
              <span className="tf-tnum text-right font-medium">
                {formatCompactCurrency(participation.importe_total)}
              </span>
              <p className="text-tf-body text-muted-foreground">
                {participation.otros_miembros?.length
                  ? `Con ${participation.otros_miembros.join(", ")}`
                  : "Sin otros miembros identificados"}
              </p>
              <p className="text-tf-body text-muted-foreground text-right">
                {formatNumber(participation.contratos)}{" "}
                {participation.contratos === 1 ? "adjudicación" : "adjudicaciones"} de la UTE
              </p>
            </li>
          ))}
        </ul>
      </div>
    </Seccion>
  );
}
