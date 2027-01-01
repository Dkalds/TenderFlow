"use client";

/**
 * El mapa de la competencia: cada empresa es un país y su tamaño, lo que gana. El color
 * responde a la pregunta activa. Las islas son las que no caben en tierra.
 */

import * as React from "react";

import { formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import type { Metrica } from "../../_hooks/competidores-types";
import type { Empresa, Modo } from "../../_lib/preguntas";
import { mapaDeTerritorios } from "../../_lib/territorios";
import { pinta } from "../../_lib/tonos";
import { MapaCargando, MapaTerritorios, useLienzo } from "./mapa-territorios";

const SIN_EMPRESAS: readonly Empresa[] = [];
const piezas = (empresas: readonly Empresa[]) =>
  empresas.map((e) => ({ id: e.nombre, valor: e.peso, nombre: e.corto }));

const describe = (e: Empresa) =>
  `${e.corto}: ${e.count === 1 ? "1 contrato" : `${formatNumber(e.count)} contratos`}${e.importe ? `, ${formatCompactCurrency(e.importe)}, ${formatPercent(e.cuota)} de cuota` : ", sin importe publicado"}`;

interface Props {
  empresas: readonly Empresa[];
  porImporte: readonly Empresa[];
  metrica: Metrica;
  modo: Modo;
  elegida: string | undefined;
  rival: string | undefined;
  onPulsar: (nombre: string) => void;
}

export function MapaCompetencia({ empresas, porImporte, metrica, modo, elegida, rival, onPulsar }: Props) {
  const lienzo = useLienzo();
  // Dibujarlo cuesta un par de décimas: primero se pinta lo demás.
  const visibles = React.useDeferredValue(empresas, SIN_EMPRESAS);
  const base = React.useDeferredValue(porImporte, SIN_EMPRESAS);
  const deImporte = React.useMemo(() => mapaDeTerritorios(piezas(base), lienzo), [base, lienzo]);
  const mapa = React.useMemo(
    () => (visibles === base ? deImporte : mapaDeTerritorios(piezas(visibles), lienzo, { previos: deImporte.sitios })),
    [visibles, base, deImporte, lienzo],
  );
  const porNombre = React.useMemo(() => new Map(visibles.map((e) => [e.nombre, e])), [visibles]);

  if (!mapa.paises.length) return <MapaCargando />;

  const mayor = visibles[0]?.peso ?? 0;
  return (
    <MapaTerritorios
      mapa={mapa}
      etiqueta="Mapa de la competencia: cada territorio es una empresa y su tamaño, lo que gana"
      de={(nombre) => {
        const empresa = porNombre.get(nombre);
        if (!empresa) return undefined;
        const tono = pinta(modo, empresa, mayor, metrica);
        // Las islas son el resto: con la pregunta de siempre van todas de un tono.
        return { ...tono, dice: describe(empresa), rellenoIsla: modo === "manda" ? "fill-rio-2" : tono.relleno };
      }}
      elegida={elegida}
      rival={rival}
      onPulsar={onPulsar}
    />
  );
}
