"use client";

import { ANCLA_COMPARABLES, TOPE_BAJA, bajaPct, entreBajas } from "@/components/bajas-comparables";
import { RepartoOfertas } from "@/components/competencia-esperada";
import { BarraIntervalo, BarraPct } from "@/components/console/dibujos";
import { StatCell, StatStrip } from "@/components/console/panel";
import { plazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { Badge } from "@/components/ui/badge";
import { useCompetenciaEsperada } from "@/hooks/use-competencia-esperada";
import { useMarco } from "@/hooks/use-licitacion";
import { usePrediccionBaja } from "@/hooks/use-prediccion-baja";
import { usePriceScenarios } from "@/hooks/use-price-scenarios";
import { adjudicacionesDeCohorte } from "@/lib/cohorte-precio";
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
 * en una tira (`StatStrip`): importe, fecha límite, baja de lo ya adjudicado y
 * ofertas esperadas. La puntuación va junto al título (`FichaCota`), y su cifra
 * exacta sobre el desglose.
 *
 * Una estimación lo dice en su rótulo. Baja y ofertas salen de las mismas
 * consultas que los bloques de Competencia (`usePriceScenarios`,
 * `usePrediccionBaja`, `useCompetenciaEsperada`): una sola petición para la
 * cifra y para el bloque.
 */

const ETIQUETA_ESTIMACION = (
  <Badge variant="outline" size="sm">
    Estimación
  </Badge>
);

/**
 * La baja real si ya se adjudicó y, si no, a cuánto bajaron los contratos
 * parecidos: un hecho que se puede abrir. La mediana del modelo solo ocupa este
 * sitio cuando la API dice que mejora a la de su segmento (`p50_fiable`).
 */
function CifraBaja({ licitacionId, onBajas }: { licitacionId: string; onBajas?: () => void }) {
  const { data, isPending } = usePrediccionBaja(licitacionId);
  const deComparables = !isPending && data?.baja_real == null && !data?.p50_fiable;
  const comparables = usePriceScenarios(licitacionId, null, { enabled: deComparables });

  if (data?.baja_real != null) {
    return (
      <StatCell
        label="Baja real"
        value={formatPercent(data.baja_real * 100)}
        hint={data.importe_adjudicado != null ? `Adjudicada por ${formatCurrency(data.importe_adjudicado)}` : undefined}
      />
    );
  }
  if (data?.p50_fiable && data.p50 != null && data.p10 != null && data.p90 != null) {
    return (
      <StatCell
        label="Baja esperada"
        badge={ETIQUETA_ESTIMACION}
        value={bajaPct(data.p50)}
        grafico={<BarraIntervalo desde={data.p10} hasta={data.p90} mediana={data.p50} tope={TOPE_BAJA} />}
        hint={`Lo normal aquí: ${entreBajas(data.p10, data.p90)}`}
      />
    );
  }

  const rotulo = "Baja en lo ya adjudicado";
  if (isPending || comparables.isPending) return <StatCell label={rotulo} value={null} loading />;
  const escenarios = comparables.data;
  if (!escenarios) return <StatCell label={rotulo} value="—" hint="No se pudo cargar" />;
  const reparto = escenarios.distribution;
  if (!reparto) {
    return (
      <StatCell
        label={rotulo}
        value="—"
        hint={escenarios.tender_amount_base === "sin_iva" ? "Sin contratos parecidos" : "Sin presupuesto sin IVA"}
      />
    );
  }
  const suficientes = escenarios.sample_quality !== "insuficiente";
  const cuantas = adjudicacionesDeCohorte(reparto.n, escenarios.cohort);
  const claseVer = "text-primary font-medium whitespace-nowrap hover:underline";
  const [desde, hasta] = [bajaPct(reparto.p25_discount), bajaPct(reparto.p75_discount)];
  return (
    <StatCell
      label={rotulo}
      value={!suficientes ? "—" : desde === hasta ? desde : `${desde} – ${hasta}`}
      grafico={
        suficientes ? (
          <BarraIntervalo
            desde={reparto.p25_discount}
            hasta={reparto.p75_discount}
            mediana={reparto.p50_discount}
            tope={TOPE_BAJA}
          />
        ) : undefined
      }
      hint={
        <>
          {suficientes ? `La mitad de ${cuantas}` : `Solo ${cuantas}`}.{" "}
          {onBajas ? (
            <button type="button" className={claseVer} onClick={onBajas}>
              Ver cuáles
            </button>
          ) : (
            <a href={`#${ANCLA_COMPARABLES}`} className={claseVer}>
              Ver cuáles
            </a>
          )}
        </>
      }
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
        incumbente
          ? `Contrato anterior: ${incumbente}`
          : estimacion == null
            ? "Sin estimación"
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
 * - `onBajas`: abre los contratos parecidos donde van en una pestaña; sin él, un
 *   enlace a su ancla.
 */
export function FichaCifras({
  licitacion: l,
  columnas,
  onBajas,
}: {
  licitacion: LicitacionDetail;
  columnas: 2 | 4;
  onBajas?: () => void;
}) {
  const plazo = plazoVisual(l.fecha_limite);
  const { data: marco } = useMarco(l.sistema_contratacion === "sda" ? l.id_externo : null);
  // En un SDA la fecha límite es la de la primera fase: «Vencida» diría que ya no se puede entrar.
  const sigueAbierto = marco?.admite_empresas && (!plazo || plazo.banda === "pasado");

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
      hint={
        sigueAbierto ? (
          "Sigue admitiendo empresas"
        ) : plazo ? (
          <span className={cn("font-medium", tonoPlazo(plazo))}>{plazo.texto}</span>
        ) : undefined
      }
    />,
    <CifraBaja key="baja" licitacionId={l.id_externo} onBajas={onBajas} />,
    <CifraOfertas key="ofertas" licitacionId={l.id_externo} />,
  ];

  return <StatStrip columns={columnas}>{celdas}</StatStrip>;
}
