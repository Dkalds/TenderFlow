"use client";

import { ListFilter } from "lucide-react";
import { CotaScore } from "@/components/console/chip-banda";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { SeguirBoton } from "@/components/seguir-boton";
import { Pista } from "@/components/ui/pista";
import { StatusBadge } from "@/components/ui/status-badge";
import { estaCerrada } from "@/lib/estados";
import { cn, EMPTY, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { MAGNITUD } from "../../_lib/en-plazo/catalogo";
import { SIN_CIFRA, SIN_IMPORTE, type Licitacion } from "../../_lib/en-plazo/columna";
import {
  esDimension,
  SIN_DATO,
  type Columna,
  type Dimension,
  type Fila,
  type Magnitud,
} from "../../_lib/en-plazo/filtros";
import { cuantas, type RotuloValor } from "../../_lib/en-plazo/orden";
import { cifra } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { DiasPlazo } from "../dias-plazo";

/** Lo que una celda necesita de la mesa: estable mientras se arrastra, para no repintar las filas. */
export interface Herramientas {
  rotulo: RotuloValor;
  abrir: Mesa["abrir"];
}

/**
 * Un valor de la fila que filtra: se pulsa y pregunta si verlo solo, sumarlo o excluirlo.
 * Fuera del tabulador (serían cientos de paradas): lo mismo se hace desde el menú de su
 * columna y desde «Añadir filtro».
 */
export function Valor({
  d,
  valor,
  nota,
  rotulo,
  abrir,
  className,
}: Herramientas & {
  d: Dimension;
  valor: string;
  /** Lo que hay que saber del valor y no se lee en la celda. */
  nota?: string;
  className?: string;
}) {
  const nombre = rotulo(d, valor);
  return (
    <Pista
      contenido={
        <span className="flex items-center gap-1.5">
          <ListFilter aria-hidden="true" className="h-3.5 w-3.5 flex-none" />
          {nombre}
          {nota && ` (${nota})`}
        </span>
      }
    >
      <button
        type="button"
        tabIndex={-1}
        aria-haspopup="dialog"
        // Al cerrarse el menú el foco vuelve aquí: eso no es pasar por encima.
        onFocus={(event) => event.preventDefault()}
        onClick={(event) => {
          event.stopPropagation();
          abrir(event.currentTarget, { tipo: "valor", d, valor });
        }}
        className={cn(
          "hover:text-primary relative min-w-0 truncate rounded-sm text-left decoration-1 underline-offset-4 transition-colors hover:underline",
          valor === SIN_DATO && "text-muted-foreground",
          className,
        )}
      >
        {nombre}
        {/* Sin `left-0`, ir hasta él corre el nombre dentro del recorte. */}
        {nota && <span className="sr-only left-0"> ({nota})</span>}
      </button>
    </Pista>
  );
}

/** Los valores de una columna que puede traer varios: dos a la vista y los demás, contados. */
function Varios({ d, fila, compacta, ...util }: Herramientas & { d: Dimension; fila: Fila; compacta: boolean }) {
  const [primero, segundo, ...resto] = fila.valores[d];
  return (
    // `-mt-0.5`: las líneas de 24 px, lo que hace falta para pulsarlas, siguen alineadas con el título.
    <span className={cn("flex min-w-0", compacta ? "items-center gap-1.5" : "-mt-0.5 flex-col items-start")}>
      <Valor
        d={d}
        valor={primero}
        className={cn(
          "min-h-6 max-w-full",
          d === "tecnologia" && "font-medium",
          !compacta && !segundo && "line-clamp-2 py-0.5 whitespace-normal",
        )}
        {...util}
      />
      {segundo && (
        <span className="text-muted-foreground text-tf-meta flex max-w-full min-w-0 items-center gap-1">
          <span>y</span>
          <Valor d={d} valor={segundo} className="min-h-6" {...util} />
          {resto.length > 0 && (
            <Pista contenido={resto.map((valor) => util.rotulo(d, valor)).join(", ")}>
              <span className="flex-none">y {resto.length} más</span>
            </Pista>
          )}
        </span>
      )}
    </span>
  );
}

function Tecnologias(props: Herramientas & { fila: Fila; compacta: boolean }) {
  const { fila, rotulo, abrir } = props;
  const [estimada] = fila.valores.estimada;
  if (fila.valores.tecnologia[0] !== SIN_DATO || estimada === SIN_DATO) return <Varios d="tecnologia" {...props} />;
  // Sin término del diccionario, la del clasificador: el borde discontinuo la distingue, y filtra por la estimada.
  return (
    <Valor
      d="estimada"
      valor={estimada}
      nota="estimada"
      rotulo={rotulo}
      abrir={abrir}
      className="border-input text-tf-micro text-muted-foreground block max-w-full rounded-md border border-dashed px-1.5 py-0.5 font-medium"
    />
  );
}

export function Plazo({ fila: { lic }, compacta }: { fila: Fila; compacta: boolean }) {
  const { fecha_limite: fecha, estado } = lic;
  const plazo = plazoVisual(fecha);
  if (!fecha || !plazo) return <span className="text-muted-foreground">Sin fecha</span>;
  // A una cerrada no le queda plazo que contar, aunque se adjudicara antes de que acabase.
  const cerrada = plazo.dias < 0 || estaCerrada(estado);
  return (
    <>
      <span className={cn("tf-tnum", !cerrada && (compacta ? "mr-2" : "block"))}>{formatFechaExpediente(fecha)}</span>
      {!cerrada && <DiasPlazo plazo={plazo} corto={compacta} />}
    </>
  );
}

export const Estado = ({ fila: { lic } }: { fila: Fila }) => (
  <StatusBadge value={lic.estado} kind="estado" className="text-tf-micro" />
);

export function Puntuacion({ fila }: { fila: Fila }) {
  const { score, band } = fila.lic;
  return (
    <Pista contenido={band ?? "Sin puntuar"}>
      <span className="inline-flex">
        <CotaScore score={score ?? undefined} banda={band ?? undefined} />
        <span className="sr-only"> {band ?? "Sin puntuar"}</span>
      </span>
    </Pista>
  );
}

export function Estrella({ fila: { id, lic } }: { fila: Fila }) {
  return (
    <Pista contenido="Lo que sigues está en Mi Watchlist">
      {/* El control único de ADR-031 §C (el mismo del Radar). */}
      <SeguirBoton
        targetType="licitacion"
        targetId={id}
        etiqueta={lic.titulo}
        variante="icono"
        icono="estrella"
        clases={{
          base: "tf-pressable diana-tactil grid h-6 w-6 flex-none place-items-center rounded-md",
          activo: "text-primary",
          inactivo: "text-muted-foreground",
        }}
      />
    </Pista>
  );
}

/** Una cifra o una fecha, o qué falta. */
function Medida({ fila, m }: { fila: Fila; m: Magnitud }) {
  const { lee, intervalo, unidad, vacio } = MAGNITUD[m];
  const entre = intervalo?.(fila.lic);
  if (entre) return <span>{entre}%</span>;
  const leida = lee(fila.lic);
  // «Sin lotes» es un dato, pero no es lo que se busca en esa columna.
  const falta = leida == null || leida === "" ? vacio : unidad === "lotes" && leida === 0 ? "Sin lotes" : null;
  if (falta) return <span className="text-muted-foreground">{falta}</span>;
  if (typeof leida === "string") return <span className="tf-tnum">{formatFechaExpediente(leida)}</span>;
  return (
    <span className={cn(m === "importe" && "font-semibold")}>
      {unidad === "euros"
        ? formatCurrency(leida)
        : unidad === "dia"
          ? null
          : // La cabecera ya dice «Ofertas esperadas».
            unidad === "esperadas"
            ? leida
            : cifra(Math.round(leida! * 10) / 10, unidad)}
    </span>
  );
}

/** Lo adjudicado en contratos basados y cuántos son: que no publiquen importe no quita que los haya. */
function Negocio({
  negocio,
  compacta,
  falta,
}: {
  negocio: Licitacion["negocio_enlazado"];
  compacta: boolean;
  falta: boolean;
}) {
  // «Sin dato» es que la fuente no lo da. Si no se ha podido contar, lo dice el aviso de arriba, y
  // en las que ya no están en plazo no se cuenta: llegan sin el campo.
  if (!negocio) {
    return <span className="text-muted-foreground">{falta || negocio === undefined ? EMPTY : SIN_CIFRA}</span>;
  }
  return (
    <>
      <span className="font-semibold">{negocio.importe == null ? SIN_IMPORTE : formatCurrency(negocio.importe)}</span>
      <span className={cn("text-muted-foreground text-tf-meta", compacta ? "ml-2" : "block")}>
        {cuantas(negocio.contratos, "contrato", "contratos")}
      </span>
    </>
  );
}

/** El contenido de una celda, según su columna. */
export function Celda({
  fila,
  columna,
  compacta,
  sinNegocio,
  ...util
}: Herramientas & { fila: Fila; columna: Columna; compacta: boolean; sinNegocio: boolean }) {
  switch (columna) {
    case "tecnologia":
      return <Tecnologias fila={fila} compacta={compacta} {...util} />;
    case "certificaciones":
    case "adjudicatario":
      return <Varios d={columna} fila={fila} compacta={compacta} {...util} />;
    case "cierre":
      return <Plazo fila={fila} compacta={compacta} />;
    case "score":
      return <Puntuacion fila={fila} />;
    case "basados":
      return <Negocio negocio={fila.lic.negocio_enlazado} compacta={compacta} falta={sinNegocio} />;
    case "basados_organo":
      return <Negocio negocio={fila.lic.negocio_del_organo} compacta={compacta} falta={sinNegocio} />;
    case "estado":
      return <Estado fila={fila} />;
    default:
      return esDimension(columna) ? (
        <Valor
          d={columna}
          valor={fila.valores[columna][0]}
          className={compacta ? "block w-full" : "line-clamp-2 whitespace-normal"}
          {...util}
        />
      ) : (
        <Medida fila={fila} m={columna} />
      );
  }
}
