import type { ReactNode } from "react";

import { formatCompactCurrency, formatNumber } from "@/lib/utils";

/**
 * Cuántos contratos vencen, en una frase. Mientras falte la cifra es una pregunta: un
 * titular con un guion o un cero de relleno afirmaría algo que no se sabe.
 */
export function TitularRenovaciones({
  totales,
  meses,
  detalle,
  children,
}: {
  totales: { contratos_venciendo: number; importe_en_juego: number } | null | undefined;
  meses: string;
  detalle: ReactNode;
  children: ReactNode;
}) {
  const n = totales?.contratos_venciendo;
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 pt-1 pb-1">
      <div className="min-w-0">
        <h2 className="font-display text-tf-title max-w-[60ch] font-semibold text-balance">
          {n === undefined ? (
            "Qué contratos vencen y quién los tiene"
          ) : n === 0 ? (
            `Ningún contrato vence en los próximos ${meses} meses`
          ) : (
            <>
              <span className="tf-tnum text-primary">{formatNumber(n)}</span>{" "}
              {n === 1 ? "contrato vence" : "contratos vencen"} en los próximos {meses} meses
              {totales!.importe_en_juego > 0 && `: ${formatCompactCurrency(totales!.importe_en_juego)} en juego`}
            </>
          )}
        </h2>
        <p className="text-tf-body text-muted-foreground mt-1 max-w-[75ch]">{detalle}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}
