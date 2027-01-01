"use client";

import { ListFilter } from "lucide-react";
import { CotaScore } from "@/components/console/chip-banda";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { SeguirBoton } from "@/components/seguir-boton";
import { Pista } from "@/components/ui/pista";
import { StatusBadge } from "@/components/ui/status-badge";
import { cn, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { SIN_DATO, type Columna, type Dimension, type Fila } from "../../_lib/en-plazo/filtros";
import type { RotuloValor } from "../../_lib/en-plazo/orden";
import type { Mesa } from "../../_hooks/use-mesa";
import { DONDE_LO_QUE_SIGUES, Tecnologia } from "../detalle-celdas";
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
  rotulo,
  abrir,
  className,
}: Herramientas & { d: Dimension; valor: string; className?: string }) {
  const nombre = rotulo(d, valor);
  return (
    <Pista
      contenido={
        <span className="flex items-center gap-1.5">
          <ListFilter aria-hidden="true" className="h-3.5 w-3.5 flex-none" />
          {nombre}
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
          "hover:text-primary min-w-0 truncate rounded-sm text-left decoration-1 underline-offset-4 transition-colors hover:underline",
          valor === SIN_DATO && "text-muted-foreground",
          className,
        )}
      >
        {nombre}
      </button>
    </Pista>
  );
}

const NADIE = () => undefined;

function Tecnologias({ fila, compacta, ...util }: Herramientas & { fila: Fila; compacta: boolean }) {
  const [primera, segunda, ...resto] = fila.valores.tecnologia;
  // Sin término del diccionario, la del clasificador, que va marcada como estimada y no filtra.
  if (primera === SIN_DATO && fila.lic.ml_tech_principal) {
    return <Tecnologia row={{ ...fila.lic, tecnologia: null }} activo={false} onToggle={NADIE} />;
  }
  return (
    // `-mt-0.5`: las líneas de 24 px, lo que hace falta para pulsarlas, siguen alineadas con el título.
    <span className={cn("flex min-w-0", compacta ? "items-center gap-1.5" : "-mt-0.5 flex-col items-start")}>
      <Valor
        d="tecnologia"
        valor={primera}
        className={cn(
          "min-h-6 max-w-full font-medium",
          !compacta && !segunda && "line-clamp-2 py-0.5 whitespace-normal",
        )}
        {...util}
      />
      {segunda && (
        <span className="text-muted-foreground text-tf-meta flex max-w-full min-w-0 items-center gap-1">
          <span>y</span>
          <Valor d="tecnologia" valor={segunda} className="min-h-6" {...util} />
          {resto.length > 0 && (
            <Pista contenido={resto.map((valor) => util.rotulo("tecnologia", valor)).join(", ")}>
              <span className="flex-none">y {resto.length} más</span>
            </Pista>
          )}
        </span>
      )}
    </span>
  );
}

export function Plazo({ fecha, compacta }: { fecha: string | null | undefined; compacta: boolean }) {
  const plazo = plazoVisual(fecha);
  if (!fecha || !plazo) return <span className="text-muted-foreground">Sin fecha</span>;
  return (
    <>
      <span className={cn("tf-tnum", compacta ? "mr-2" : "block")}>{formatFechaExpediente(fecha)}</span>
      <DiasPlazo plazo={plazo} corto={compacta} />
    </>
  );
}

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
    <Pista contenido={DONDE_LO_QUE_SIGUES}>
      {/* El control único de ADR-031 §C (el mismo del Radar y del histórico). */}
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

/** El contenido de una celda, según su columna. */
export function Celda({
  fila,
  columna,
  compacta,
  ...util
}: Herramientas & { fila: Fila; columna: Columna; compacta: boolean }) {
  const { lic } = fila;
  switch (columna) {
    case "tecnologia":
      return <Tecnologias fila={fila} compacta={compacta} {...util} />;
    case "importe":
      return lic.importe == null ? (
        <span className="text-muted-foreground">Sin importe</span>
      ) : (
        <span className="font-semibold">{formatCurrency(lic.importe)}</span>
      );
    case "cierre":
      return <Plazo fecha={lic.fecha_limite} compacta={compacta} />;
    case "score":
      return <Puntuacion fila={fila} />;
    case "publicacion":
      return lic.fecha_publicacion ? (
        <span className="tf-tnum">{formatFechaExpediente(lic.fecha_publicacion)}</span>
      ) : (
        <span className="text-muted-foreground">Sin fecha</span>
      );
    case "estado":
      return <StatusBadge value={lic.estado} kind="estado" className="text-tf-micro" />;
    default:
      return (
        <Valor
          d={columna}
          valor={fila.valores[columna][0]}
          className={compacta ? "block w-full" : "line-clamp-2 whitespace-normal"}
          {...util}
        />
      );
  }
}
