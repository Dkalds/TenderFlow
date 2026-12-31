/**
 * Quién tiene qué abierto hoy y qué de eso pide atención, fila a fila. Una por
 * miembro activo, también los que no tienen nada.
 *
 * Una cifra que pide atención lleva a lo que cuenta: el enlace abre el tablero
 * con los filtros que en el servidor siguen la misma regla
 * (`tests/test_pursuits_filtros_tablero.py` lo comprueba cifra a cifra).
 */
import * as React from "react";
import Link from "next/link";

import {
  enlaceTablero,
  PLAZOS,
  SIN_RESPONSABLE,
  type FiltrosEnUrl,
} from "@/app/(dashboard)/oportunidades/_lib/filtros-tablero";
import { PanelEmpty } from "@/components/console/panel";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Schemas } from "@/lib/api-types";
import { cn, EMPTY, formatCompactCurrency, formatNumber } from "@/lib/utils";

type Responsable = Schemas["CargaResponsable"];

/** En móvil la fila es una ficha: cada celda ocupa su renglón y lleva su rótulo delante. */
const CELDA = "max-md:flex max-md:items-baseline max-md:justify-between max-md:gap-3 max-md:px-0 max-md:py-1";

function Rotulo({ children }: { children: React.ReactNode }) {
  return <span className="text-tf-meta text-muted-foreground md:hidden">{children}</span>;
}

/** Los cuatro avisos: qué cuentan, cómo se llaman y qué filtro del tablero los abre. */
function avisosDeCarga(horizonte: number): {
  campo: "plazos_proximos" | "plazos_vencidos" | "sin_proxima_accion" | "acciones_vencidas";
  rotulo: string;
  tono: "warning" | "destructive";
  /** `null` si el tablero no tiene un filtro que cuente lo mismo. */
  filtro: Partial<FiltrosEnUrl> | null;
}[] {
  const plazo = PLAZOS.find((opcion) => opcion.value === `${horizonte}d`)?.value;
  return [
    {
      campo: "plazos_proximos",
      rotulo: `Plazo en ${horizonte} días`,
      tono: "warning",
      filtro: plazo ? { plazo } : null,
    },
    {
      campo: "plazos_vencidos",
      rotulo: "Plazo vencido",
      tono: "destructive",
      filtro: { plazo: "vencido" },
    },
    {
      campo: "sin_proxima_accion",
      rotulo: "Sin próxima acción",
      tono: "warning",
      filtro: { accion: "sin_accion" },
    },
    {
      campo: "acciones_vencidas",
      rotulo: "Acción vencida",
      tono: "destructive",
      filtro: { accion: "vencida" },
    },
  ];
}

function Fila({ persona, maximo, horizonte }: { persona: Responsable; maximo: number; horizonte: number }) {
  const abiertas = persona.abiertas;
  const responsable = persona.user_id == null ? SIN_RESPONSABLE : String(persona.user_id);
  const nombre = persona.user_id == null ? "Sin responsable" : (persona.nombre ?? `Usuario #${persona.user_id}`);
  return (
    <TableRow className="max-md:block max-md:py-3">
      <TableCell className="font-medium max-md:block max-md:px-0 max-md:py-1">
        {abiertas > 0 ? (
          <Link href={enlaceTablero({ responsable })} className="hover:text-primary hover:underline">
            {nombre}
          </Link>
        ) : (
          <span className="text-muted-foreground">{nombre}</span>
        )}
      </TableCell>
      <TableCell className={CELDA}>
        <Rotulo>Abiertas</Rotulo>
        <div className="flex items-center gap-2">
          <svg className="h-3 w-24 flex-none" viewBox="0 0 100 1" preserveAspectRatio="none" aria-hidden="true">
            <rect className="fill-secondary/60" width="100" height="1" />
            <rect className="fill-primary-ramp-3" height="1" width={(abiertas / maximo) * 100} />
          </svg>
          <span className="tf-tnum font-semibold">{formatNumber(abiertas)}</span>
        </div>
      </TableCell>
      <TableCell className={cn(CELDA, "tf-tnum text-right")}>
        <Rotulo>Presentadas</Rotulo>
        {formatNumber(persona.presentadas)}
      </TableCell>
      <TableCell className={cn(CELDA, "tf-tnum text-right")}>
        <Rotulo>Importe sin presentar</Rotulo>
        <span>
          {/* Todo sin importe publicado no es «0 €»: es que no se sabe. */}
          {persona.importe_en_preparacion_eur > 0 || persona.sin_importe === 0
            ? formatCompactCurrency(persona.importe_en_preparacion_eur)
            : EMPTY}
          {persona.sin_importe > 0 ? (
            <span className="text-tf-micro text-muted-foreground block">
              {formatNumber(persona.sin_importe)} sin importe
            </span>
          ) : null}
        </span>
      </TableCell>
      {avisosDeCarga(horizonte).map((aviso) => {
        const n = persona[aviso.campo];
        const clase = aviso.tono === "warning" ? "text-warning" : "text-destructive";
        return (
          // En la ficha de móvil un cero no aporta: queda sólo lo que pide atención.
          <TableCell key={aviso.campo} className={cn(CELDA, "tf-tnum text-right", n === 0 && "max-md:hidden")}>
            <Rotulo>{aviso.rotulo}</Rotulo>
            {n === 0 ? (
              <span className="text-muted-foreground">0</span>
            ) : aviso.filtro ? (
              <Link
                href={enlaceTablero({ responsable, ...aviso.filtro })}
                aria-label={`${formatNumber(n)}: ${aviso.rotulo.toLowerCase()}, ${nombre}`}
                className={cn("diana-tactil font-semibold underline-offset-2 hover:underline", clase)}
              >
                {formatNumber(n)}
              </Link>
            ) : (
              <span className={cn("font-semibold", clase)}>{formatNumber(n)}</span>
            )}
          </TableCell>
        );
      })}
    </TableRow>
  );
}

export function AvisosPersona({ carga }: { carga: Schemas["CargaEquipo"] }) {
  const responsables = carga.responsables ?? [];
  const maximo = Math.max(1, ...responsables.map((persona) => persona.abiertas ?? 0));
  const horizonte = carga.horizonte_dias;
  if (responsables.length === 0) {
    return <PanelEmpty size="sm" title="Nadie en el equipo todavía" hint="Invita a alguien desde Equipo." />;
  }
  return (
    <>
      <p className="text-tf-body text-muted-foreground max-w-[80ch]">
        El importe y los avisos solo cuentan lo que está sin presentar. Cada aviso abre sus oportunidades en el tablero.
      </p>
      <Table className="max-md:block" aria-label="Avisos por persona">
        <TableHeader className="max-md:hidden">
          <TableRow>
            <TableHead>Persona</TableHead>
            <TableHead>Abiertas</TableHead>
            <TableHead className="text-right">Presentadas</TableHead>
            <TableHead className="text-right">Importe sin presentar</TableHead>
            {avisosDeCarga(horizonte).map((aviso) => (
              <TableHead key={aviso.campo} className="text-right">
                {aviso.rotulo}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody className="max-md:block">
          {responsables.map((persona) => (
            <Fila key={persona.user_id ?? "sin-responsable"} persona={persona} maximo={maximo} horizonte={horizonte} />
          ))}
        </TableBody>
      </Table>
    </>
  );
}
