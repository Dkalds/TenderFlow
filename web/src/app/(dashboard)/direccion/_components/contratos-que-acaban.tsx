"use client";

/**
 * Lo ganado que se acaba: cuántos contratos terminan antes de seis meses y cuántos
 * no tienen la renovación preparada. Es de hoy, no del periodo elegido. Si no hay
 * ninguno o no se pudo leer, no sale: los contratos tienen su pantalla.
 */
import Link from "next/link";

import { useCarteraResumen } from "@/hooks/use-cartera";
import { formatNumber } from "@/lib/utils";
import { dinero } from "../_lib/cumbre";

export function ContratosQueAcaban() {
  const { data } = useCarteraResumen();
  if (!data?.vencen_6_meses) return null;
  const { vencen_6_meses: n, vencen_6_meses_importe_eur: importe, sin_renovacion_preparada: sin } = data;
  const renovacion =
    sin === 0
      ? `Ya tienes preparada la renovación${n === 1 ? "" : " de todos"}.`
      : sin === n
        ? `${n === 1 ? "No tiene" : "Ninguno tiene"} la renovación preparada.`
        : `${formatNumber(sin)} no ${sin === 1 ? "tiene" : "tienen"} la renovación preparada.`;
  return (
    <section aria-labelledby="contratos-que-acaban" className="border-divider border-t pt-5">
      <h2 id="contratos-que-acaban" className="font-display text-tf-title text-balance">
        {n === 1 ? "Se te acaba un contrato" : `Se te acaban ${formatNumber(n)} contratos`} antes de seis meses
        {importe ? `, por ${dinero(importe)}` : ""}
      </h2>
      <p className="text-tf-body text-muted-foreground mt-1 flex flex-wrap items-center gap-x-4">
        {renovacion}
        <Link
          href="/oportunidades?vista=cartera"
          className="text-primary inline-flex min-h-11 items-center underline underline-offset-2 md:min-h-8"
        >
          {n === 1 ? "Ver el contrato" : "Ver los contratos"}
        </Link>
      </p>
    </section>
  );
}
