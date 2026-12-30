"use client";

import { RepartoOfertas } from "@/components/competencia-esperada";
import { BarraPct } from "@/components/console/dibujos";
import { StatCell, StatStrip } from "@/components/console/panel";
import { BarraBaja } from "@/components/prediccion-baja";
import { plazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { Badge } from "@/components/ui/badge";
import { useCompetenciaEsperada } from "@/hooks/use-competencia-esperada";
import { usePrediccionBaja } from "@/hooks/use-prediccion-baja";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { cn, formatCurrency, formatFechaExpediente, formatNumber, formatPercent } from "@/lib/utils";
import { duracionLegible, mesesDeEjecucion } from "./ficha-fechas";

/**
 * Debajo del importe: su base (ADR-032 §A), el mismo importe con IVA cuando la
 * fuente lo publica y cuánto dura el contrato. La duración sale de las fechas
 * de inicio y fin; sin ellas, de la que publica el anuncio.
 */
export function pieDeImporte(l: LicitacionDetail): string | undefined {
  const base = l.importe_tipo === "sin_iva" ? "Sin IVA" : l.importe_tipo === "con_iva" ? "Con IVA" : null;
  const conIva =
    l.importe_tipo !== "con_iva" && l.importe_con_iva != null ? `${formatCurrency(l.importe_con_iva)} con IVA` : null;
  const meses = mesesDeEjecucion(l.fecha_inicio, l.fecha_fin);
  const duracion = meses
    ? `${formatNumber(meses)} ${meses === 1 ? "mes" : "meses"}`
    : duracionLegible(l.duracion_valor, l.duracion_unidad);
  const partes = [base, conIva, duracion ? `ejecución de ${duracion}` : null].filter(Boolean);
  if (partes.length === 0) return undefined;
  const texto = partes.join(" · ");
  return texto.charAt(0).toLocaleUpperCase("es") + texto.slice(1);
}

/**
 * Las cifras con las que se decide si mirar una licitación, arriba y pegadas
 * en una tira (`StatStrip`): importe, fecha límite, baja esperada y ofertas
 * esperadas. La puntuación va junto al título (`FichaCota`), y su cifra exacta
 * sobre el desglose.
 *
 * Baja y ofertas son estimaciones y lo dicen en su rótulo. Las dos salen de las
 * mismas consultas que los bloques de Competencia (`usePrediccionBaja`,
 * `useCompetenciaEsperada`): una sola petición para la cifra y para el bloque.
 */

/** Las predicciones de baja llegan como fracción (0,124), no como porcentaje. */
const pct = (fraccion: number) => formatPercent(fraccion * 100);

const ETIQUETA_ESTIMACION = (
  <Badge variant="outline" size="sm">
    Estimación
  </Badge>
);

function CifraBaja({ licitacionId }: { licitacionId: string }) {
  const { data, isPending, isError } = usePrediccionBaja(licitacionId);
  if (isPending) return <StatCell label="Baja esperada" value={null} loading />;
  if (isError || !data) return <StatCell label="Baja esperada" value="—" hint="Sin estimación" />;
  if (data.baja_real != null) {
    return (
      <StatCell
        label="Baja real"
        value={pct(data.baja_real)}
        hint={data.importe_adjudicado != null ? `Adjudicada por ${formatCurrency(data.importe_adjudicado)}` : undefined}
      />
    );
  }
  if (data.p50 == null) return <StatCell label="Baja esperada" value="—" hint="Sin estimación" />;
  return (
    <StatCell
      label="Baja esperada"
      badge={ETIQUETA_ESTIMACION}
      value={pct(data.p50)}
      grafico={
        data.p10 != null && data.p90 != null ? <BarraBaja p10={data.p10} p50={data.p50} p90={data.p90} /> : undefined
      }
      hint={data.p10 != null && data.p90 != null ? `Intervalo 80%: ${pct(data.p10)} – ${pct(data.p90)}` : undefined}
    />
  );
}

function CifraOfertas({ licitacionId }: { licitacionId: string }) {
  const { data, isPending, isError } = useCompetenciaEsperada(licitacionId);
  if (isPending) return <StatCell label="Ofertas esperadas" value={null} loading />;
  const estimacion = isError ? null : data?.ofertas.estimacion;
  const incumbente = data?.incumbente?.adjudicatario;
  const ofertas = data?.ofertas;
  const segmento = ofertas?.estimacion_nivel === "organo_cpv4" ? ofertas.organo_cpv4 : ofertas?.cpv4;
  return (
    <StatCell
      label="Ofertas esperadas"
      badge={estimacion != null ? ETIQUETA_ESTIMACION : undefined}
      value={estimacion != null ? `~${formatNumber(estimacion)}` : "—"}
      grafico={estimacion != null && segmento ? <RepartoOfertas segmento={segmento} /> : undefined}
      hint={
        // Primero, porque cambia lo que significa la cifra: no es de parecidos.
        estimacion != null && ofertas?.estimacion_nivel === "global"
          ? "Media de todo el mercado"
          : incumbente
            ? `Contrato anterior: ${incumbente}`
            : estimacion == null
              ? "Sin muestra comparable"
              : segmento
                ? `${formatPercent(segmento.pct_oferta_unica, 0)} de parecidos, con oferta única`
                : undefined
      }
    />
  );
}

/**
 * - `columnas={2}`: el inspector, dos por fila.
 * - `columnas={4}`: la ficha completa, todas en una fila desde `lg`.
 */
export function FichaCifras({
  licitacion: l,
  columnas,
  className,
}: {
  licitacion: LicitacionDetail;
  columnas: 2 | 4;
  className?: string;
}) {
  const plazo = plazoVisual(l.fecha_limite);

  const celdas = [
    <StatCell key="importe" label="Importe" value={formatCurrency(l.importe)} hint={pieDeImporte(l)} />,
    <StatCell
      key="plazo"
      label="Fecha límite"
      value={formatFechaExpediente(l.fecha_limite)}
      grafico={
        plazo && plazo.banda !== "pasado" ? (
          <BarraPct pct={plazo.pct} color="currentColor" className={tonoPlazo(plazo, "text-muted-foreground")} />
        ) : undefined
      }
      // El color de la rampa nunca va solo: lo acompaña el texto con los días.
      hint={plazo ? <span className={cn("font-medium", tonoPlazo(plazo))}>{plazo.texto}</span> : undefined}
    />,
    <CifraBaja key="baja" licitacionId={l.id_externo} />,
    <CifraOfertas key="ofertas" licitacionId={l.id_externo} />,
  ];

  return (
    <StatStrip columns={columnas} className={className}>
      {celdas}
    </StatStrip>
  );
}
