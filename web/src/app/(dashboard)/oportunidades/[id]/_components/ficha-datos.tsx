"use client";

import type * as React from "react";
import dynamic from "next/dynamic";
import { REJILLA_DATOS, ROTULO_DATO } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { iniciales, plazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { useLicitacion } from "@/hooks/use-licitacion";
import { esTerminal, faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { textoAdjudicacion } from "@/lib/adjudicacion-explicada";
import type { LicitacionDetail } from "@/lib/api-types";
import { cn, formatCompactCurrency, formatDate } from "@/lib/utils";
import { BotonEditar } from "./boton-editar";

// Los editores solo existen mientras se edita una celda, y son lo único de la
// pestaña Resumen que valida con zod (`numeroDeTexto`) y pinta un `Select`:
// llegan al pulsar el lápiz. El hueco tiene la forma del editor —campo y fila
// de botones— para que la celda no salte cuando llega.
function EsqueletoEditor() {
  return (
    <span className="flex flex-col gap-1.5" aria-hidden="true">
      <Skeleton className="h-8 w-full" />
      <Skeleton className="h-7 w-32" />
    </span>
  );
}
const EditorOferta = dynamic(() => import("./ficha-datos-editores").then((modulo) => modulo.EditorOferta), {
  loading: EsqueletoEditor,
});
const EditorResponsable = dynamic(() => import("./ficha-datos-editores").then((modulo) => modulo.EditorResponsable), {
  loading: EsqueletoEditor,
});

/** Las cifras de media celda; la de licitación, que abre la rejilla, va una talla por encima. */
const CIFRA = "tf-tnum font-display text-tf-title font-semibold";

/** Los dos datos de la rejilla que se editan en su propia celda. */
export type CampoDeDatos = "oferta" | "responsable";

/**
 * Los datos que sostienen la decisión, en una rejilla de celdas pegadas.
 *
 * Abre el importe de licitación, la primera cifra que se mira para decidir;
 * debajo, lo que se va a ofertar y cuándo hay que entregarlo, y al final quién
 * responde y cuándo se adjudica. El órgano no ocupa celda: lo dice el subtítulo
 * de la cabecera. Ninguna cifra se calcula aquí: el pursuit y el expediente las
 * traen hechas.
 *
 * La oferta y el responsable se editan en su celda. Son los dos huecos que más
 * piden los pasos de salida, y antes se rellenaban al final de «Todos los
 * campos», a un scroll de distancia de donde se veía que faltaban. `editando`
 * lo controla la ficha, que abre la celda también desde el paso pendiente.
 */
export function FichaDatos({
  pursuit,
  editando = null,
  onEditar,
}: {
  pursuit: Pursuit;
  editando?: CampoDeDatos | null;
  onEditar?: (campo: CampoDeDatos | null) => void;
}) {
  const cerrada = esTerminal(pursuit.status);
  const sinImporte = pursuit.offer_price_eur == null;
  const adjudicacion = textoAdjudicacion(pursuit.expected_award);

  return (
    <div className="flex flex-col gap-1.5">
      <dl aria-label="Datos de la oportunidad" className={cn(REJILLA_DATOS, "grid-cols-2 md:max-xl:grid-cols-6")}>
        {/* Cuánto vale: la cifra que abre la columna. */}
        <ImporteLicitacion pursuit={pursuit} />

        <Celda
          // Espacio duro: en la celda estrecha la base no se parte.
          etiqueta={"Oferta prevista, sin\u00a0IVA"}
          accion={
            onEditar && editando !== "oferta" ? (
              <BotonEditar
                etiqueta={sinImporte ? "Anotar la oferta prevista" : "Editar la oferta prevista"}
                onClick={() => onEditar("oferta")}
              />
            ) : null
          }
        >
          {editando === "oferta" && onEditar ? (
            <EditorOferta pursuit={pursuit} onCerrar={() => onEditar(null)} />
          ) : (
            <span
              className={cn(sinImporte ? "text-tf-body font-medium" : CIFRA, sinImporte && !cerrada && "text-warning")}
            >
              {sinImporte ? "Sin importe" : formatCompactCurrency(pursuit.offer_price_eur)}
            </span>
          )}
        </Celda>

        <CeldaPlazo pursuit={pursuit} />

        <Celda
          etiqueta="Responsable"
          ancha
          accion={
            onEditar && editando !== "responsable" ? (
              <BotonEditar
                etiqueta={pursuit.responsible_name ? "Cambiar el responsable" : "Asignar un responsable"}
                onClick={() => onEditar("responsable")}
              />
            ) : null
          }
        >
          {editando === "responsable" && onEditar ? (
            <EditorResponsable pursuit={pursuit} onCerrar={() => onEditar(null)} />
          ) : (
            <span className="flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className={cn(
                  "text-tf-micro grid h-5 w-5 flex-none place-items-center rounded-full font-semibold",
                  pursuit.responsible_name
                    ? "bg-primary-selected text-primary"
                    : "border-divider text-muted-foreground border border-dashed",
                )}
              >
                {iniciales(pursuit.responsible_name)}
              </span>
              <span className="text-tf-body min-w-0 truncate font-medium">
                {pursuit.responsible_name ?? "Sin asignar"}
              </span>
            </span>
          )}
        </Celda>

        {/* A ancho completo: su base es una frase entera, y en media celda
            la estiraba hasta siete líneas y descuadraba la rejilla. */}
        {cerrada ? (
          <Celda etiqueta="Importe adjudicado" ancha>
            <span className={CIFRA}>{formatCompactCurrency(pursuit.awarded_amount_eur)}</span>
          </Celda>
        ) : (
          <Celda etiqueta="Adjudicación prevista" pie={adjudicacion.base} ancha>
            <span className="text-tf-body font-medium">
              {adjudicacion.valor}
              {adjudicacion.metodo === "estimacion" ? (
                <Badge size="sm" className="ml-1.5 align-middle">
                  Estimación
                </Badge>
              ) : null}
            </span>
          </Celda>
        )}
      </dl>
      <p className="text-muted-foreground text-tf-micro px-1">Actualizada el {formatDate(pursuit.updated_at)}</p>
    </div>
  );
}

/**
 * Cuánto queda para entregar o, si la oferta ya no se prepara, cuándo se
 * entregó: ahí contar los días, o decir «Vencido», sería una falsa alarma.
 */
function CeldaPlazo({ pursuit }: { pursuit: Pursuit }) {
  const plazo = plazoVisual(pursuit.tender_deadline);
  const enPlazo = faltaPresentar(pursuit.status);

  if (!enPlazo && pursuit.submitted_at) {
    return (
      <Celda etiqueta="Presentada el" pie={plazo ? `Plazo: ${plazo.fecha}` : undefined}>
        <span className="text-tf-body font-medium">{formatDate(pursuit.submitted_at)}</span>
      </Celda>
    );
  }
  return (
    <Celda etiqueta="Plazo de presentación">
      {!plazo ? (
        <span className="text-tf-body font-medium">Sin fecha límite</span>
      ) : !enPlazo ? (
        <span className="text-tf-body font-medium">{plazo.fecha}</span>
      ) : (
        <span className="flex flex-wrap items-baseline gap-x-1.5">
          <span className={cn(plazo.banda === "pasado" ? "text-tf-body font-semibold" : CIFRA, tonoPlazo(plazo))}>
            {plazo.banda === "pasado" ? "Vencido" : `${plazo.dias} d`}
          </span>
          <span className="text-muted-foreground text-tf-micro">
            {plazo.fecha}
            {plazo.hora && ` · ${plazo.hora} (hora peninsular)`}
          </span>
        </span>
      )}
    </Celda>
  );
}

/**
 * El importe de lo que se licita: el del lote si la oportunidad es de un lote,
 * porque es sobre ese presupuesto sobre el que se puja (S3.1). Un lote que el
 * pliego ya no publica no tiene importe propio que enseñar: la etiqueta dice que
 * el que se ve es el del expediente, igual que los escenarios.
 */
export function importeDeOportunidad(pursuit: Pursuit, licitacion: LicitacionDetail | undefined) {
  const lote = pursuit.lote_numero
    ? licitacion?.lotes?.find((candidato) => candidato.numero === pursuit.lote_numero)
    : undefined;
  if (lote) return { importe: lote.importe, etiqueta: `Importe del lote ${pursuit.lote_numero}` };
  return {
    importe: licitacion?.importe,
    etiqueta: pursuit.lote_numero ? "Importe del expediente" : "Importe de licitación",
  };
}

/**
 * Sale del expediente (`useLicitacion`), la misma consulta que la pestaña
 * «Expediente», así que abrirla después no pide nada más. `importe` es la base
 * sin IVA en lo ingerido desde `v113` y puede no serlo en lo anterior
 * (ADR-032): por eso la etiqueta no afirma «sin IVA».
 */
function ImporteLicitacion({ pursuit }: { pursuit: Pursuit }) {
  const { data: licitacion, isPending, isError } = useLicitacion(pursuit.licitacion_id);
  const { importe, etiqueta } = importeDeOportunidad(pursuit, licitacion);

  return (
    <Celda etiqueta={etiqueta} ancha="primera">
      {isPending ? (
        <span className="text-tf-display flex h-[1lh] items-center">
          <Skeleton className="h-[0.8em] w-32 rounded-sm" />
        </span>
      ) : isError ? (
        // Un fallo no es «sin importe»: la pestaña «Expediente» lo dice con
        // Reintentar (la consulta es la misma y no lanza toast).
        <span className="text-muted-foreground text-tf-body">No se pudo cargar</span>
      ) : importe != null ? (
        <span className="tf-tnum font-display text-tf-display font-semibold">{formatCompactCurrency(importe)}</span>
      ) : (
        <span className="text-muted-foreground text-tf-body">Sin importe publicado</span>
      )}
    </Celda>
  );
}

/**
 * Una celda de la rejilla: rótulo de dato (`ROTULO_DATO`, el de `Fact`) y
 * valor. No es `Fact` porque aquí hace falta lo que `Fact` no tiene: la
 * semántica de `dl` (`dt`/`dd`), el botón de editar junto al rótulo y un pie.
 */
function Celda({
  etiqueta,
  pie,
  accion,
  ancha = false,
  children,
}: {
  etiqueta: string;
  pie?: string;
  accion?: React.ReactNode;
  /** `primera`: ancha en la columna, y un tercio cuando la rejilla va a lo ancho. */
  ancha?: boolean | "primera";
  children: React.ReactNode;
}) {
  return (
    <div
      className={cn(
        "bg-card flex min-w-0 flex-col justify-between px-4 py-3 md:max-xl:col-span-2",
        ancha && "col-span-2",
        ancha === true && "md:max-xl:col-span-3",
      )}
    >
      {/* El botón de editar va dentro del `dt` y no en un envoltorio: un
          grupo de `dl` solo admite `dt` y `dd` como hijos. */}
      <dt className="mb-1 flex items-center justify-between gap-1">
        <span className={ROTULO_DATO}>{etiqueta}</span>
        {accion}
      </dt>
      <dd>{children}</dd>
      {pie ? <dd className="text-muted-foreground text-tf-micro mt-0.5">{pie}</dd> : null}
    </div>
  );
}
