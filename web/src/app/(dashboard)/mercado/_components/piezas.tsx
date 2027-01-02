"use client";

/** Lo que comparten las tres vistas de Mercado. */
import { ArrowRight, Download } from "lucide-react";
import Link from "next/link";

import { FraseBanda } from "@/components/layout/banda";
import { claseVistaMarco } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { medidas } from "@/lib/medidas";
import { hrefAbiertas } from "@/lib/plazo-licitaciones";
import { cn } from "@/lib/utils";
import { filtrosDe, POCAS, procedencia, verEnPlazo, type Ambito, type Mercado } from "../_lib/cifras";
import { exportarMercado, type VistaMercado } from "../_lib/exportar";
import type { Titular } from "../_lib/panorama";

/** Lo que recibe cada vista. */
export interface PropsVista {
  mercado: Mercado;
  ambito: Ambito;
  /** La comunidad elegida en Territorio. */
  ccaa: string | null;
  /** La pestaña pedida por un enlace antiguo a los códigos CPV. */
  porCpv: boolean;
  onTecnologia: (codigo: string) => void;
  /** Elige una tecnología y abre Panorama con ella. */
  onPanorama: (codigo: string) => void;
  onComunidad: (ccaa: string) => void;
  /** Abre Territorio, en una comunidad o en la que más publica. */
  onTerritorio: (ccaa: string | null) => void;
}

/**
 * En estrecho la versal no cabe: el rótulo va en minúscula y solo la columna que ordena lleva flecha, que cae
 * debajo. `flex-row`, porque al revés (`CabeceraOrdenable`) `justify-end` la dejaría en el borde contrario.
 */
export const CABECERA_ESTRECHA =
  "@max-3xl:[&_button]:min-h-11 @max-3xl:[&_button]:flex-row @max-3xl:[&_button]:flex-wrap @max-3xl:[&_button]:content-center @max-3xl:[&_button]:justify-end @max-3xl:[&_button]:tracking-normal @max-3xl:[&_button]:normal-case @max-3xl:aria-[sort=none]:[&_svg]:hidden";

/** La frase que abre la vista. Cambia al elegir tecnología sin mover el foco: se anuncia. */
export function Frase({ titular: { primera, segunda, detalle } }: { titular: Titular }) {
  return (
    <div aria-live="polite" className="min-w-0 flex-[1_1_28rem]">
      <FraseBanda primera={primera} segunda={segunda} />
      {detalle && (
        <p className="text-tf-lede text-rail-foreground mt-3 max-w-[65ch] font-normal text-pretty">{detalle}</p>
      )}
    </div>
  );
}

export function BotonEnPlazo({ ambito, ccaa, cuantas }: { ambito: Ambito; ccaa?: string; cuantas: number }) {
  return (
    <Button asChild size="lg" className="px-5 max-md:h-12 max-md:w-full">
      <Link href={hrefAbiertas(filtrosDe(ambito, ccaa))}>
        {verEnPlazo(cuantas)}
        <ArrowRight aria-hidden="true" />
      </Link>
    </Button>
  );
}

/** Un grupo cerrado de opciones sobre la banda, como las pestañas de arriba. */
export function Opciones<T extends string>({
  nombre,
  opciones,
  valor,
  onCambio,
}: {
  nombre: string;
  opciones: readonly { clave: T; rotulo: string }[];
  valor: T;
  onCambio: (clave: T) => void;
}) {
  return (
    <div role="group" aria-label={nombre} className="bg-rail-hover flex gap-0.5 rounded-xl p-1 max-md:w-full">
      {opciones.map(({ clave, rotulo }) => (
        <button
          key={clave}
          type="button"
          aria-pressed={clave === valor}
          onClick={() => onCambio(clave)}
          className={cn(
            claseVistaMarco(clave === valor),
            "max-md:text-tf-meta max-md:leading-tight max-md:whitespace-normal",
          )}
        >
          {rotulo}
        </button>
      ))}
    </div>
  );
}

/** Una barra con la cifra al lado: compara dentro de su columna. La cifra va aparte, en el texto. */
export function Barra({ valor, tope, className }: { valor: number; tope: number; className?: string }) {
  return (
    <span aria-hidden="true" className={cn("block h-2", className)}>
      <span
        ref={medidas({ width: `${tope > 0 ? (100 * valor) / tope : 0}%` })}
        className="bg-primary-ramp-3 block h-full rounded-r-sm"
      />
    </span>
  );
}

function ComoSeCalcula() {
  return (
    <details>
      <summary className="text-primary hover:text-foreground diana-tactil w-fit cursor-pointer font-medium transition-colors">
        Cómo se calcula
      </summary>
      <ul className="max-w-[75ch] list-disc space-y-1.5 pt-2 pl-5">
        <li>
          Solo cuentan las plataformas que están enteras en los dos años. Las demás harían parecer que se licita más
          cuando solo se recogen más.
        </li>
        <li>Una licitación puede contar en varias tecnologías, pero en el total cuenta una vez.</li>
        <li>
          El presupuesto típico es el del medio: la mitad de las licitaciones tiene uno más alto y la mitad, más bajo.
        </li>
        <li>
          La oferta única y lo que baja el precio salen de los contratos adjudicados en los dos últimos años que dicen
          cuántas ofertas recibieron. Lo que baja el precio también es el del medio.
        </li>
        <li>Con menos de {POCAS} casos no se da una media: cambiaría con cada licitación.</li>
        <li>Lo que está en plazo es lo de hoy, en todas las plataformas. Los importes van sin IVA.</li>
      </ul>
    </details>
  );
}

/** De dónde salen las cifras, cómo se calculan y la descarga de lo que se ve. */
export function Pie({ mercado, ambito, vista }: { mercado: Mercado; ambito: Ambito; vista: VistaMercado }) {
  return (
    <footer className="text-tf-meta text-muted-foreground flex flex-wrap items-start justify-between gap-x-8 gap-y-3 pt-1">
      <div className="min-w-0 flex-[1_1_26rem] space-y-1.5">
        <p className="max-w-[75ch] text-pretty">{procedencia(mercado, ambito)}</p>
        <ComoSeCalcula />
      </div>
      <Button
        variant="outline"
        size="sm"
        className="max-md:h-11"
        onClick={() => exportarMercado(mercado, ambito, vista)}
      >
        <Download aria-hidden="true" />
        Exportar
      </Button>
    </footer>
  );
}
