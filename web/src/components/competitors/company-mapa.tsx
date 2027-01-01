"use client";

/** El país de una empresa: cada provincia es un organismo que le compra y su tamaño, cuánto. */

import * as React from "react";

import { nombreCortoOrgano } from "@/lib/organo";
import { formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import {
  MapaCargando,
  MapaTerritorios,
  useLienzo,
} from "@/app/(dashboard)/competencia/_components/competidores/mapa-territorios";
import { mapaDeTerritorios } from "@/app/(dashboard)/competencia/_lib/territorios";
import { tonoPorTamano } from "@/app/(dashboard)/competencia/_lib/tonos";

import type { CompanyBreakdown } from "./company-profile-types";

const SIN_ORGANOS: readonly CompanyBreakdown[] = [];

const describe = (o: CompanyBreakdown) =>
  `${o.label}: ${o.contratos === 1 ? "1 contrato" : `${formatNumber(o.contratos)} contratos`}, ${formatCompactCurrency(o.importe)}, el ${formatPercent(o.cuota_empresa_pct, 0)} de lo que ha ganado`;

export function CompanyMapa({
  organos,
  elegido,
  onPulsar,
}: {
  /** De más a menos importe, todos con alguno. */
  organos: readonly CompanyBreakdown[];
  elegido: string | undefined;
  onPulsar: (organo: string) => void;
}) {
  const lienzo = useLienzo();
  // Dibujarlo cuesta un par de décimas: primero se pinta lo demás.
  const visibles = React.useDeferredValue(organos, SIN_ORGANOS);
  const mapa = React.useMemo(
    () =>
      mapaDeTerritorios(
        visibles.map((o) => ({ id: o.label, valor: o.importe, nombre: nombreCortoOrgano(o.label) })),
        lienzo,
      ),
    [visibles, lienzo],
  );
  const porNombre = React.useMemo(() => new Map(visibles.map((o) => [o.label, o])), [visibles]);

  if (!mapa.paises.length) return <MapaCargando />;

  return (
    <MapaTerritorios
      mapa={mapa}
      etiqueta="Quién le compra: cada provincia es un organismo y su tamaño, lo que le ha comprado"
      de={(nombre) => {
        const organo = porNombre.get(nombre);
        return (
          organo && {
            ...tonoPorTamano(organo.importe, visibles[0].importe),
            cifra: formatCompactCurrency(organo.importe),
            dice: describe(organo),
            rellenoIsla: "fill-rio-2",
          }
        );
      }}
      elegida={elegido}
      conCosta
      onPulsar={onPulsar}
    />
  );
}

/** La letra pequeña: qué es cada provincia, quién se queda en las islas y cuántos no están. */
export function PieDelMapa({ elegibles, organos }: { elegibles: number; organos: number }) {
  return (
    <p className="text-tf-meta text-rail-muted mt-3">
      Cada provincia es un organismo; su tamaño, lo que le ha comprado.
      {elegibles > useLienzo().paises ? " Las islas son organismos que le compran menos." : null}
      {elegibles < organos ? ` Salen los ${formatNumber(elegibles)} que más, de ${formatNumber(organos)}.` : null}
    </p>
  );
}
