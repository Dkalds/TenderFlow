"use client";

import Link from "next/link";
import { BellPlus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { SegmentoRenovaciones } from "../../_hooks/use-segmento-renovaciones";

/**
 * El segmento que se está mirando, y cómo pedir que te avisen de él.
 *
 * Lo que filtra la barra ya se lee en sus chips; aquí van los tres criterios que
 * la barra no tiene y que solo llegan con el enlace de un aviso. Un filtro que se
 * aplica sin verse es un contrato que falta sin explicación.
 *
 * «Avisarme» no crea nada: abre «Nueva regla» de Mi Watchlist con los filtros
 * puestos, que es donde se ve cuánto avisaría antes de guardarla.
 */
export function RenovacionesSegmento({ segmento }: { segmento: SegmentoRenovaciones }) {
  const { propios, alerta, hayFiltros, filtraImporte } = segmento;
  if (!hayFiltros) {
    return (
      <p className="max-w-[78ch] text-pretty text-tf-meta text-muted-foreground">
        Filtra por tecnología, comunidad o importe y podrás pedir que te avisemos, con meses de margen, cuando venza un
        contrato de ese segmento.
      </p>
    );
  }
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        {propios.map(({ clave, rotulo, valor }) => (
          <Button
            key={clave}
            type="button"
            variant="tinted"
            size="sm"
            onClick={() => segmento.quitarPropio(clave)}
            aria-label={`Quitar el filtro ${rotulo}: ${valor}`}
            className="max-w-full"
          >
            <span className="truncate">
              {rotulo}: {valor}
            </span>
            <X aria-hidden="true" />
          </Button>
        ))}
        {alerta.href && (
          <Button asChild variant="outline" size="sm">
            <Link href={alerta.href}>
              <BellPlus aria-hidden="true" />
              Avisarme de este segmento
            </Link>
          </Button>
        )}
      </div>
      <p className="max-w-[78ch] text-pretty text-tf-meta text-muted-foreground">
        {alerta.href && "Crea una regla que avisa de los contratos que vencen y de las licitaciones nuevas. "}
        {alerta.sinGuardar.length > 0 &&
          `Una regla no guarda ${alerta.sinGuardar.map((f) => `«${f}»`).join(", ")}: ${
            alerta.href ? "avisaría también de lo que queda fuera." : "deja un solo valor para poder pedir el aviso."
          } `}
        {filtraImporte && "El importe que se filtra es el adjudicado, sin IVA."}
      </p>
    </div>
  );
}
