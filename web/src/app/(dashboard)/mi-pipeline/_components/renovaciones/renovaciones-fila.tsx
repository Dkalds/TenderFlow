"use client";

import { ExternalLink } from "lucide-react";
import { AVISO_PESTANA_NUEVA } from "@/components/ui/aviso-pestana-nueva";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { TableCell } from "@/components/ui/table";
import { Pista } from "@/components/ui/pista";
import { cuandoToca, plazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { SERIE_PRINCIPAL } from "@/lib/chart-colors";
import { entreCuando, haciaCuando, porQueEseMargen, relicitacionDe, seEspera } from "@/lib/relicitacion";
import { esMarco } from "@/lib/sistema-contratacion";
import { urlHttp } from "@/lib/url-http";
import { cn, diaISO, formatCurrency, formatDate, formatPercent, truncate } from "@/lib/utils";
import type { MarcaPropia, RenovacionRow } from "../../_hooks/use-renovaciones";

/**
 * Qué dice la última celda cuando el contrato ya es tuyo.
 *
 * Es el cruce fila a fila de `use-renovaciones.ts` aterrizando en pantalla:
 * ofrecer «Anticipar» sobre un contrato que ya está en tu cartera —o sobre uno
 * que ya anticipaste— obligaba a abrir Oportunidades para descubrirlo.
 */
const MARCA_PROPIA: Record<MarcaPropia, { texto: string; explicacion: string }> = {
  cartera: {
    texto: "En tu cartera",
    explicacion: "Lo tiene adjudicado tu organización. Su renovación se prepara en Oportunidades › Contratos.",
  },
  anticipada: {
    texto: "Anticipada",
    // «Ya tiene», no «tiene abierta»: el listado de oportunidades trae también
    // las cerradas, y prometer que sigue viva sería decir más de lo que se sabe.
    explicacion: "Tu organización ya tiene una oportunidad sobre este expediente.",
  },
};

/** Cuándo se espera que vuelva a licitarse, o que ya ha salido. De dónde sale la estimación va en la pista. */
function NuevoConcurso({ fila }: { fila: RenovacionRow }) {
  const hoy = diaISO();
  const punto = relicitacionDe(fila, hoy);
  if (!punto) return <span className="text-tf-meta text-muted-foreground">Sin estimar</span>;
  const limite = fila.relicitacion_limite;
  const cierre = limite && `${limite < hoy ? "Cerró" : "Cierra"} el ${formatDate(limite)}`;
  return (
    <Pista contenido={porQueEseMargen(fila)}>
      <span className="flex flex-col gap-1">
        <span className="first-letter:uppercase">
          {punto === "publicada" ? "ya ha salido" : punto === "luego" ? haciaCuando(fila) : seEspera(fila, hoy)}
        </span>
        <span className="text-tf-meta tf-tnum text-muted-foreground">
          {punto === "publicada" ? cierre : entreCuando(fila)}
        </span>
      </span>
    </Pista>
  );
}

/**
 * Las nueve celdas de un contrato que vence.
 *
 * Es el `itemContent` de la tabla virtualizada, así que se pinta y se descarta
 * al vuelo mientras se hace scroll: nada de estado propio aquí dentro.
 *
 * `maxScore` es el máximo del top servido y llega como prop porque la columna
 * «Oportunidad» es **relativa**: sin el mismo denominador para todas las filas,
 * cada una diría un número que no se puede comparar con el de al lado
 * (ADR-014). El `stopPropagation` de los dos controles evita que pulsarlos
 * dispare además la navegación al detalle que lleva la fila entera.
 */
export function CeldasRenovacion({
  fila,
  maxScore,
  riesgoAlto,
  onAnticipar,
}: {
  fila: RenovacionRow;
  maxScore: number;
  /** El corte con el que el servidor cuenta los KPIs; sin él, ninguna fila va en rojo. */
  riesgoAlto: number | undefined;
  /** Ausente con el rol de solo lectura. */
  onAnticipar?: (licitacionId: string) => void;
}) {
  const relativo = maxScore > 0 ? Math.round((fila._score / maxScore) * 100) : 0;
  const propio = fila._propio ? MARCA_PROPIA[fila._propio] : null;
  const anuncio = urlHttp(fila.url);
  const plazo = plazoVisual(fila.fecha_fin_efectiva);
  const enProrroga = (fila.dias_restantes ?? 0) < 0;
  const concurso = fila.relicitacion_licitacion_id;

  return (
    <>
      <TableCell className="whitespace-nowrap">
        <div className="flex flex-col gap-1">
          <span className="flex items-center gap-1.5">
            {formatDate(fila.fecha_fin_efectiva)}
            {/* Sólo el ~6% de estas fechas las publica la fuente: se marca esa,
                y que las demás son estimadas lo dice la cabecera de la lista. */}
            {fila.fecha_fin_origen === "real" && <Badge size="sm">publicada</Badge>}
            {enProrroga && (
              <Pista contenido="Ya debía haber acabado, pero su valor estimado deja margen para una prórroga que seguiría en marcha">
                <Badge variant="outline" size="sm">
                  en prórroga
                </Badge>
              </Pista>
            )}
          </span>
          {plazo && (
            // En prórroga no ha vencido nada: el rojo del plazo pasado diría que llegas tarde.
            <span
              className={cn(
                "text-tf-meta tf-tnum",
                enProrroga ? "text-muted-foreground" : tonoPlazo(plazo, "text-muted-foreground"),
              )}
            >
              {cuandoToca(plazo.dias)}
            </span>
          )}
          {fila.prorroga_meses != null && (
            <span className="text-tf-micro text-muted-foreground">
              +{fila.prorroga_meses} {fila.prorroga_meses === 1 ? "mes" : "meses"} de prórroga
              {fila.fecha_fin_con_prorroga ? ` → ${formatDate(fila.fecha_fin_con_prorroga)}` : ""}
            </span>
          )}
        </div>
      </TableCell>
      <TableCell className="max-w-[320px]">
        <div className="flex items-start gap-1.5">
          <span className="leading-snug">{truncate(fila.titulo ?? fila.licitacion_id, 90)}</span>
          {esMarco(fila.sistema_contratacion) && (
            // Lo que vence es el marco entero: la fila es uno de sus admitidos.
            <Badge variant="outline" size="sm" className="mt-0.5 flex-none">
              {fila.sistema_contratacion === "sda" ? "SDA" : "Acuerdo marco"}
            </Badge>
          )}
          {anuncio && (
            <a
              href={anuncio}
              target="_blank"
              rel="noopener noreferrer"
              className="text-muted-foreground hover:text-foreground mt-0.5 shrink-0 transition-colors"
              aria-label={`Abrir anuncio original${AVISO_PESTANA_NUEVA}`}
              onClick={(e) => e.stopPropagation()}
            >
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          )}
        </div>
      </TableCell>
      <TableCell className="whitespace-nowrap">
        <NuevoConcurso fila={fila} />
      </TableCell>
      <TableCell className="max-w-[220px]">
        <div className="flex items-center gap-1.5">
          <span className="truncate">{fila.empresa ?? "—"}</span>
          {fila.es_ute ? (
            <Badge variant="outline" size="sm">
              UTE
            </Badge>
          ) : null}
        </div>
      </TableCell>
      <TableCell className="text-muted-foreground max-w-[220px] truncate">{fila.organo_contratacion ?? "—"}</TableCell>
      <TableCell className="text-right font-medium whitespace-nowrap">
        {fila.importe_adjudicado != null ? formatCurrency(fila.importe_adjudicado) : "—"}
      </TableCell>
      <TableCell className="text-right whitespace-nowrap">
        {fila.riesgo_cambio != null ? (
          // `Pista` y no `title`: se abre también en táctil, y dice que la
          // cifra es una estimación, no un dato publicado, y de dónde sale: sin
          // versión la calculó la regla histórica, no el modelo.
          <Pista
            contenido={
              fila.retencion_model_version != null
                ? `Estimación del modelo de retención (v${fila.retencion_model_version})`
                : "Estimación histórica: cuánto cambian de proveedor los contratos parecidos"
            }
          >
            <Badge variant={riesgoAlto != null && fila.riesgo_cambio >= riesgoAlto ? "destructive" : "outline"}>
              {formatPercent(fila.riesgo_cambio * 100, 0)}
            </Badge>
          </Pista>
        ) : (
          <span className="text-tf-meta text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell className="text-right whitespace-nowrap">
        {fila._score > 0 ? (
          <Pista contenido="Riesgo × importe × urgencia, sobre 100 respecto al más alto de la lista">
            <span className="inline-flex items-center justify-end gap-2">
              <svg aria-hidden="true" className="h-1.5 w-12" viewBox="0 0 100 6" preserveAspectRatio="none">
                <rect width="100" height="6" className="fill-muted" />
                <rect width={relativo} height="6" fill={SERIE_PRINCIPAL} />
              </svg>
              <span className="tf-tnum w-7 font-medium">{relativo}</span>
            </span>
          </Pista>
        ) : (
          <span className="text-tf-meta text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell className="text-right whitespace-nowrap">
        {propio ? (
          // Un rótulo, no un control: el estado ya está tomado y un botón
          // deshabilitado sólo prometería una acción que no existe aquí. El
          // porqué va en una `Pista` —el `title` nativo no llega ni al teclado
          // ni al táctil— y su disparador no es focusable, así que la tabla no
          // gana doscientas paradas de tabulación.
          <Pista contenido={propio.explicacion}>
            <span className="border-divider bg-muted text-tf-micro text-muted-foreground inline-flex h-6 items-center rounded-md border px-2 font-medium">
              {propio.texto}
            </span>
          </Pista>
        ) : concurso ? (
          // Ya no hay nada que anticipar: lo que toca es mirar el que ha salido.
          <Button asChild size="xs" variant="outline">
            <EnlaceFicha
              idExterno={concurso}
              aria-label={`Ver el nuevo concurso de ${truncate(fila.titulo ?? fila.licitacion_id, 60)}`}
              onClick={(e) => e.stopPropagation()}
            >
              Ver concurso
            </EnlaceFicha>
          </Button>
        ) : onAnticipar ? (
          <Button
            type="button"
            size="xs"
            variant="outline"
            // Doscientos botones llamados «Anticipar» son doscientas entradas
            // idénticas en la lista de controles del lector de pantalla; el
            // nombre accesible dice sobre qué contrato actúa cada uno.
            aria-label={`Anticipar la renovación de ${truncate(fila.titulo ?? fila.licitacion_id, 60)}`}
            onClick={(e) => {
              e.stopPropagation();
              onAnticipar(fila.licitacion_id);
            }}
          >
            Anticipar
          </Button>
        ) : (
          <span className="text-tf-meta text-muted-foreground">—</span>
        )}
      </TableCell>
    </>
  );
}
