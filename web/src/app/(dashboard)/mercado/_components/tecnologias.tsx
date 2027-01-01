"use client";

import { ArrowRight } from "lucide-react";
import { useState } from "react";

import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { CabeceraOrdenable } from "@/components/ui/cabecera-ordenable";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { useSortToggle } from "@/hooks/use-sort-toggle";
import { cn, EMPTY } from "@/lib/utils";
import { TODO } from "../_hooks/use-mercado";
import { baja, cambio, comparable, euros, mil, pctEntero, POCAS, variacion, type Ambito } from "../_lib/cifras";
import {
  competenciaDelGrupo,
  conRelieve,
  delGrupo,
  encendidas,
  GRUPOS,
  titularTecnologias,
  type Grupo,
} from "../_lib/tecnologias";
import { Vista } from "./estados";
import { Barra, CABECERA_ESTRECHA, Frase, Opciones, Pie, type PropsVista } from "./piezas";
import { Relieve } from "./relieve";

type Columna = "nombre" | "actual" | "cambio" | "presupuesto" | "ofertas" | "baja" | "plazo";

const VALOR: Readonly<Record<Columna, (a: Ambito) => number | string>> = {
  nombre: (a) => a.nombre,
  actual: (a) => a.actual,
  // Las que no se comparan van al final, no en medio como si no hubieran cambiado.
  cambio: (a) => (comparable(a) ? variacion(a.anterior, a.actual) : -Infinity),
  presupuesto: (a) => a.presupuesto_tipico ?? -1,
  ofertas: (a) => a.una_oferta_pct ?? -1,
  baja: (a) => a.baja_mediana ?? -1,
  plazo: (a) => a.en_plazo,
};
const sentido = (columna: Columna) => (columna === "nombre" ? "asc" : "desc");

/** Lo que solo cabe en una pantalla ancha. */
const ANCHA = "@max-3xl:hidden";
/** En las demás, cuatro columnas justas: todas las cifras a la derecha. */
const ESTRECHA = "@max-3xl:px-1 @max-3xl:text-right";
const ULTIMA_ESTRECHA = "@max-3xl:pr-4 @max-3xl:pl-1 @max-3xl:text-right md:@max-3xl:pr-6";

function Tabla({
  filas,
  rotulo,
  elegida,
  onElegir,
}: {
  filas: readonly Ambito[];
  rotulo: string;
  elegida?: string;
  onElegir?: (codigo: string) => void;
}) {
  const { sortKey, sortDir, toggleSort } = useSortToggle<Columna>("actual", "desc", sentido);
  const signo = sortDir === "asc" ? 1 : -1;
  const orden = [...filas].sort((a, b) => {
    const [x, y] = [VALOR[sortKey](a), VALOR[sortKey](b)];
    if (typeof x === "string") return signo * x.localeCompare(String(y), "es");
    return signo * (x - Number(y)) || 0;
  });
  const topeActual = Math.max(...filas.map((a) => a.actual));
  const topeOfertas = Math.max(...filas.map((a) => a.una_oferta_pct ?? 0));
  const cabecera = (columnKey: Columna, label: string, className?: string, numeric = false) => (
    <CabeceraOrdenable
      {...{ columnKey, label, numeric }}
      className={cn(CABECERA_ESTRECHA, className)}
      activeKey={sortKey}
      dir={sortDir}
      onSort={toggleSort}
    />
  );
  return (
    <Table aria-label="Tecnologías, con volumen, presupuesto y ofertas" className="table-fixed">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          {cabecera("nombre", rotulo, "h-11 w-[36%] pl-4 @3xl:w-[22%] md:pl-6")}
          {cabecera("actual", "Licitaciones", cn(ESTRECHA, "w-[23%] @3xl:w-[16%]"))}
          {cabecera("cambio", "Cambio en un año", ANCHA, true)}
          {cabecera("presupuesto", "Presupuesto típico", cn(ESTRECHA, "w-[23%] @3xl:w-[18%]"), true)}
          {cabecera("ofertas", "Oferta única", cn(ULTIMA_ESTRECHA, "@3xl:w-[15%] @3xl:pl-5"))}
          {cabecera("baja", "El precio baja", ANCHA, true)}
          {cabecera("plazo", "En plazo", cn(ANCHA, !onElegir && "pr-6"), true)}
          {onElegir && (
            <th scope="col" className={cn(ANCHA, "w-11")}>
              <span className="sr-only">Abrir</span>
            </th>
          )}
        </TableRow>
      </TableHeader>
      <TableBody>
        {orden.map((a) => (
          <TableRow
            key={a.codigo}
            data-state={a.codigo === elegida ? "selected" : undefined}
            className={cn("group relative h-13", !onElegir && "hover:bg-transparent")}
          >
            <th scope="row" className="py-1.5 pr-2 pl-4 text-left font-medium md:pl-6">
              {onElegir ? (
                <button
                  type="button"
                  onClick={() => onElegir(a.codigo)}
                  className="group-hover:text-primary cursor-pointer text-left underline-offset-4 transition-colors duration-110 group-hover:underline after:absolute after:inset-0"
                >
                  {a.nombre}
                </button>
              ) : (
                <>
                  <span className="text-tf-micro text-muted-foreground block font-mono font-normal">{a.codigo}</span>
                  {a.nombre}
                </>
              )}
            </th>
            <TableCell className={ESTRECHA}>
              <span className="flex items-center gap-2 @max-3xl:justify-end">
                <Barra valor={a.actual} tope={topeActual} className={cn(ANCHA, "w-1/2")} />
                {mil(a.actual)}
              </span>
            </TableCell>
            <TableCell numeric className={cn(ANCHA, !comparable(a) && "text-muted-foreground")}>
              {cambio(a)}
            </TableCell>
            <TableCell numeric className={ESTRECHA}>
              {euros(a.presupuesto_tipico)}
              {a.presupuesto_p25 != null && (
                <span className={cn(ANCHA, "text-tf-meta text-muted-foreground block")}>
                  la mitad, de {euros(a.presupuesto_p25)} a {euros(a.presupuesto_p75)}
                </span>
              )}
            </TableCell>
            <TableCell className={cn(ULTIMA_ESTRECHA, "@3xl:pl-5")}>
              <span className="flex items-center gap-2 @max-3xl:justify-end">
                <Barra valor={a.una_oferta_pct ?? 0} tope={topeOfertas} className={cn(ANCHA, "w-1/2")} />
                {a.una_oferta_pct == null ? EMPTY : pctEntero(a.una_oferta_pct)}
              </span>
            </TableCell>
            <TableCell numeric className={ANCHA}>
              {baja(a.baja_mediana)}
            </TableCell>
            <TableCell numeric className={cn(ANCHA, !onElegir && "pr-6")}>
              {mil(a.en_plazo)}
            </TableCell>
            {onElegir && (
              <td className={cn(ANCHA, "text-muted-foreground group-hover:text-primary pr-4")}>
                <ArrowRight aria-hidden="true" className="ml-auto h-4 w-4" />
              </td>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** Las tecnologías de un grupo, unas contra otras. Cada una abre su panorama. */
export function Tecnologias({ mercado, ambito, porCpv, onTecnologia, onPanorama }: PropsVista) {
  const [pedido, setPedido] = useState<{ grupo: Grupo; con: string } | null>(
    porCpv ? { grupo: "cpv", con: ambito.codigo } : null,
  );
  // Elegir otra tecnología arriba abre el grupo donde está, aunque se mirara otro.
  const suyo = ambito.grupo === "todo" ? undefined : ambito.grupo;
  const grupo = pedido?.con === ambito.codigo ? pedido.grupo : (suyo ?? pedido?.grupo ?? "fabricante");
  const lista = delGrupo(mercado, grupo);
  const elegida = suyo === grupo ? ambito : undefined;
  const conMedias = lista.filter((a) => a.actual >= POCAS);
  const sinMedias = lista.filter((a) => a.actual < POCAS);
  const relieve = conRelieve(lista, ambito.codigo);
  const abrir = grupo === "cpv" ? undefined : onPanorama;
  const { titulo, nota } = competenciaDelGrupo(lista, mercado.ambitos[0], elegida);

  return (
    <Vista
      banda={
        <div className="space-y-6 px-4 pt-5 pb-6 md:px-6 md:pt-8">
          <div className="flex flex-wrap items-end gap-x-8 gap-y-5">
            <Frase titular={titularTecnologias(mercado, grupo, elegida)} />
            <Opciones
              nombre="Cómo agrupar"
              opciones={GRUPOS}
              valor={grupo}
              onCambio={(siguiente) => {
                // La elegida no está en los otros grupos: al cambiar, se ven todas.
                const suelta = suyo !== undefined && suyo !== siguiente;
                setPedido({ grupo: siguiente, con: suelta ? TODO : ambito.codigo });
                if (suelta) onTecnologia(TODO);
              }}
            />
          </div>
          {relieve.length > 0 && (
            <Relieve
              filas={relieve}
              meses={mercado.meses}
              encendidas={encendidas(lista, grupo, elegida)}
              onElegir={abrir}
            />
          )}
        </div>
      }
    >
      <section className={cn(SUPERFICIE_PANEL, "overflow-hidden")}>
        <div className="px-4 py-5 md:px-6">
          <h3 className="font-display text-tf-title max-w-[60ch] text-balance">{titulo}</h3>
          <p className="text-tf-body text-muted-foreground mt-1 text-pretty">
            {nota}
            {abrir && " Pulsa una para ver su panorama."}
          </p>
        </div>
        {conMedias.length > 0 && (
          <Tabla
            filas={conMedias}
            rotulo={GRUPOS.find((g) => g.clave === grupo)!.columna}
            elegida={elegida?.codigo}
            onElegir={abrir}
          />
        )}
        {sinMedias.length > 0 && (
          <div className="border-divider text-tf-body flex flex-wrap items-center gap-x-4 gap-y-1 border-t px-4 py-3.5 md:px-6">
            <span className="text-muted-foreground">Con menos de {POCAS} al año, sin medias:</span>
            {sinMedias.map((a) =>
              abrir ? (
                <button
                  key={a.codigo}
                  type="button"
                  onClick={() => abrir(a.codigo)}
                  className="text-primary hover:text-foreground min-h-7 cursor-pointer font-medium transition-colors max-md:min-h-11"
                >
                  {a.nombre} ({mil(a.actual)})
                </button>
              ) : (
                <span key={a.codigo}>
                  {a.nombre} ({mil(a.actual)})
                </span>
              ),
            )}
          </div>
        )}
      </section>
      <Pie mercado={mercado} ambito={ambito} vista="tecnologias" />
    </Vista>
  );
}
