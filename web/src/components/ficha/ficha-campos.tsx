"use client";

import { Fact, REJILLA_DATOS, ROTULO_DATO } from "@/components/console/panel";
import { CodigoLegible } from "@/components/codigo-legible";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { duracionLegible, hitosDelExpediente, type Hito } from "./ficha-fechas";

/**
 * Los campos publicados del expediente, en la rejilla de 1 px de la consola.
 *
 * El órgano, la provincia y la comunidad ya van bajo el título, y la fecha
 * límite en las cifras: aquí no se repiten.
 *
 * - `inspector`: con las fechas de publicación, inicio y fin.
 * - `completa`: sin ellas, porque la ficha completa las dibuja en su
 *   calendario; a cambio, la comunidad y la provincia en campos sueltos.
 */
export function FichaCampos({
  licitacion: l,
  variante,
  className,
}: {
  licitacion: LicitacionDetail;
  variante: "inspector" | "completa";
  className?: string;
}) {
  return (
    <div
      className={cn(
        REJILLA_DATOS,
        "grid-cols-2",
        variante === "completa" && "lg:grid-cols-4",
        className,
      )}
    >
      <Fact
        label="Tipo de contrato"
        value={l.tipo_contrato ? <CodigoLegible familia="tipo_contrato" codigo={l.tipo_contrato} /> : null}
      />
      {/* F1.7 — etiqueta legible y definición desde `/meta/filters`. */}
      <Fact
        label="Procedimiento"
        value={l.procedimiento ? <CodigoLegible familia="procedimiento" codigo={l.procedimiento} /> : null}
      />
      <Fact
        label="Tramitación"
        value={l.tramitacion ? <CodigoLegible familia="tramitacion" codigo={l.tramitacion} /> : null}
      />
      <Fact label="CPV" value={l.cpv} variant="codigo" />
      <Fact label="Tecnología" value={nombreTecnologia(l.tecnologia)} />
      {variante === "inspector" ? (
        <>
          <Fact label="Publicación" value={formatFechaExpediente(l.fecha_publicacion)} variant="cifra" />
          <Fact label="Inicio" value={formatFechaExpediente(l.fecha_inicio)} variant="cifra" />
          <Fact label="Fin" value={formatFechaExpediente(l.fecha_fin)} variant="cifra" />
        </>
      ) : (
        <>
          <Fact label="Comunidad autónoma" value={l.ccaa} />
          <Fact
            label="Provincia"
            value={
              l.provincia && l.nuts_code ? (
                <>
                  {l.provincia} <span className="font-mono text-tf-micro text-muted-foreground">{l.nuts_code}</span>
                </>
              ) : (
                l.provincia
              )
            }
          />
          <Fact label="Publicación" value={formatFechaExpediente(l.fecha_publicacion)} variant="cifra" />
          <Fact
            label="Valor estimado"
            value={l.valor_estimado != null ? formatCurrency(l.valor_estimado) : null}
            variant="cifra"
          />
        </>
      )}
      {/* La duración y las prórrogas, tal como las publica el anuncio: con el
          importe son lo que dice de qué tamaño es el contrato. */}
      <Fact label="Duración" value={duracionLegible(l.duracion_valor, l.duracion_unidad)} />
      <Fact label="Prórroga" value={l.prorroga_descripcion} className={variante === "completa" ? "col-span-2" : undefined} />
    </div>
  );
}

/**
 * Clases estáticas del punto de cada hito: el JIT de Tailwind no ve una clase
 * compuesta en tiempo de ejecución. La fecha límite toma la banda de la rampa
 * de urgencia, que su texto («8 d para cierre») también dice.
 */
const PUNTO_LIMITE: Record<NonNullable<Hito["banda"]>, string> = {
  pasado: "bg-muted-foreground/60",
  critico: "bg-[hsl(var(--urgency-critical))]",
  alto: "bg-[hsl(var(--urgency-high))]",
  medio: "bg-[hsl(var(--urgency-medium))]",
  holgado: "bg-[hsl(var(--urgency-low))]",
};

const TEXTO_LIMITE: Record<NonNullable<Hito["banda"]>, string> = {
  pasado: "text-muted-foreground",
  critico: "text-[hsl(var(--urgency-critical))]",
  alto: "text-[hsl(var(--urgency-high))]",
  medio: "text-[hsl(var(--urgency-medium))]",
  holgado: "text-[hsl(var(--urgency-low))]",
};

function clasePunto(hito: Hito): string {
  if (hito.clave === "hoy") return "border-2 border-primary bg-card";
  if (hito.clave === "limite" && hito.banda) return PUNTO_LIMITE[hito.banda];
  return hito.pasado ? "bg-primary" : "bg-muted-foreground/40";
}

/**
 * Publicación, fecha límite, inicio y fin en una línea, con «hoy» en su sitio:
 * de un vistazo, si aún se puede presentar oferta y cuánto queda de contrato.
 * En móvil la línea se pone en vertical.
 */
export function FichaCalendario({
  licitacion,
  className,
}: {
  licitacion: Parameters<typeof hitosDelExpediente>[0];
  className?: string;
}) {
  const hitos = hitosDelExpediente(licitacion);
  if (hitos.length === 0) return null;
  return (
    <ol
      aria-label="Calendario del expediente"
      // Una columna igual por hito con `grid-flow-col` + `auto-cols-fr`, sin
      // contar los hitos en un `style`: la ficha se pinta en servidor y una CSP
      // sin `'unsafe-inline'` bloquea ese atributo (C2.8).
      className={cn("flex flex-col gap-2 sm:grid sm:grid-flow-col sm:auto-cols-fr sm:gap-0", className)}
    >
      {hitos.map((hito, i) => {
        const siguiente = hitos[i + 1];
        // El tramo hasta el siguiente hito está recorrido si ese hito ya pasó.
        const recorrido = siguiente?.pasado ?? false;
        return (
          <li key={hito.clave} className="flex items-center gap-2 sm:flex-col sm:items-stretch sm:gap-1.5">
            <span aria-hidden="true" className="flex flex-none items-center">
              <span className={cn("h-2.5 w-2.5 flex-none rounded-full", clasePunto(hito))} />
              {siguiente && (
                <span className={cn("hidden h-0.5 flex-1 sm:block", recorrido ? "bg-primary" : "bg-border")} />
              )}
            </span>
            <span className="flex min-w-0 flex-col sm:pr-2">
              <span className={ROTULO_DATO}>{hito.etiqueta}</span>
              <span className="tf-tnum flex flex-wrap items-baseline gap-x-1.5 text-tf-body font-medium">
                {formatFechaExpediente(hito.fecha)}{" "}
                {hito.plazo && hito.banda && (
                  <span className={cn("whitespace-nowrap text-tf-meta", TEXTO_LIMITE[hito.banda])}>{hito.plazo}</span>
                )}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
