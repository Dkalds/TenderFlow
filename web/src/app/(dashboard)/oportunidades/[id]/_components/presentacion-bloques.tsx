"use client";

import * as React from "react";
import { Check, CircleHelp, X } from "lucide-react";
import { RepartoOfertas, describirSegmento } from "@/components/competencia-esperada";
import { BarraPct, BarraTramos } from "@/components/console/dibujos";
import { PanelError } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { useCompetenciaEsperada } from "@/hooks/use-competencia-esperada";
import { usePriceScenarios, type PriceScenario } from "@/hooks/use-price-scenarios";
import { usePursuitChecklist, type ChecklistVeredicto } from "@/hooks/use-pursuit-checklist";
import type { Pursuit } from "@/hooks/use-pursuits";
import { criteriosDeCohorte } from "@/lib/cohorte-precio";
import { cn, formatCompactCurrency, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";
import { conclusionRequisitos, pliegoLeido } from "../_lib/conclusion-requisitos";

/** Cuántas líneas caben en una columna proyectada; el resto se cuenta. */
const MAX_REQUISITOS = 5;
const MAX_RIVALES = 3;

/**
 * Una pregunta del comité: la conclusión en el título, el dibujo y el detalle
 * debajo, y de dónde sale al pie.
 */
function Bloque({
  pregunta,
  conclusion,
  origen,
  consulta,
  children,
}: {
  pregunta: string;
  conclusion: string;
  origen?: string;
  consulta?: { isPending: boolean; error: unknown; refetch: () => unknown };
  children?: React.ReactNode;
}) {
  const tituloId = React.useId();
  return (
    <section aria-labelledby={tituloId} className="flex min-w-0 flex-col">
      <p className="text-tf-body text-muted-foreground">{pregunta}</p>
      <h3 id={tituloId} className="font-display text-tf-title mt-1 text-balance">
        {consulta?.isPending ? <Skeleton className="h-6 w-3/4" /> : consulta?.error ? "No se pudo cargar" : conclusion}
      </h3>
      {consulta?.isPending ? (
        <Skeleton className="mt-4 h-32 w-full rounded-md" />
      ) : consulta?.error ? (
        <PanelError
          variant="inline"
          title="Este bloque no está disponible"
          error={consulta.error}
          onRetry={() => void consulta.refetch()}
        />
      ) : (
        <>
          <div className="mt-4 space-y-4">{children}</div>
          {origen ? <p className="text-tf-meta text-muted-foreground mt-4">{origen}</p> : null}
        </>
      )}
    </section>
  );
}

const VEREDICTO: Record<ChecklistVeredicto, { texto: string; clase: string; color: string; Icono: typeof Check }> = {
  cumple: { texto: "Cumple", clase: "text-success", color: "hsl(var(--success))", Icono: Check },
  no_cumple: { texto: "No cumple", clase: "text-destructive", color: "hsl(var(--destructive))", Icono: X },
  desconocido: {
    texto: "Por comprobar",
    clase: "text-muted-foreground",
    color: "hsl(var(--muted-foreground) / 0.45)",
    Icono: CircleHelp,
  },
};

/** Por qué no hay nada que contrastar, según cómo quedó la ficha del pliego. */
const SIN_REQUISITOS: Record<string, string> = {
  pending: "La ficha del pliego se está extrayendo.",
  failed: "No se pudo leer el pliego. Se puede reintentar en la pestaña «Pliego» de la oportunidad.",
};

export function BloqueRequisitos({ pursuit }: { pursuit: Pursuit }) {
  const consulta = usePursuitChecklist(pursuit.id);
  const datos = consulta.data;
  const total = datos?.requisitos_extraidos ?? 0;
  const orden: ChecklistVeredicto[] = ["no_cumple", "desconocido", "cumple"];
  const items = (datos?.familias ?? []).filter((f) => !f.sin_hechos).flatMap((f) => f.items ?? []);
  const ordenados = orden.flatMap((v) => items.filter((item) => item.veredicto === v));
  const cuenta: Record<ChecklistVeredicto, number> = {
    no_cumple: datos?.no_cumple ?? 0,
    desconocido: datos?.desconocido_extraidos ?? 0,
    cumple: datos?.cumple ?? 0,
  };
  const resto = ordenados.length - MAX_REQUISITOS;
  const sinHechos = (datos?.familias ?? []).filter((f) => f.sin_hechos).map((f) => `«${f.etiqueta}»`);

  return (
    <Bloque
      pregunta="¿Se cumple lo que pide?"
      conclusion={datos ? conclusionRequisitos(datos) : ""}
      consulta={consulta}
      origen={total > 0 ? "Contraste con lo que tu organización tiene declarado. No decide: informa." : undefined}
    >
      {total === 0 ? (
        <p className="text-tf-lede text-muted-foreground font-normal">
          {datos?.ficha_estado == null
            ? "Falta extraer la ficha del pliego, en la pestaña «Pliego» de la oportunidad."
            : (SIN_REQUISITOS[datos.ficha_estado] ??
              "La ficha del pliego no recoge ningún requisito de solvencia, equipo ni certificados.")}
        </p>
      ) : (
        <>
          <BarraTramos
            className="h-3"
            tramos={orden.map((v) => ({ clave: v, pct: (cuenta[v] / total) * 100, color: VEREDICTO[v].color }))}
          />
          <ul className="space-y-3">
            {ordenados.slice(0, MAX_REQUISITOS).map((item, i) => {
              const { Icono, clase, texto } = VEREDICTO[item.veredicto];
              return (
                <li key={`${item.requisito}-${i}`} className="text-tf-lede flex gap-2 font-normal">
                  <Icono className={cn("mt-0.5 h-4 w-4 flex-none", clase)} aria-hidden="true" />
                  <span className="line-clamp-2 min-w-0">
                    <span className={cn("font-semibold", clase)}>{texto}: </span>
                    {item.requisito}
                  </span>
                </li>
              );
            })}
          </ul>
          {resto > 0 ? <p className="text-tf-body text-muted-foreground">Y {resto} más en la ficha.</p> : null}
          {sinHechos.length > 0 ? (
            <p className="text-tf-lede font-normal">
              {pliegoLeido(datos?.ficha_estado) ? "Sin requisitos extraídos del pliego" : "Sin contrastar"}:{" "}
              {new Intl.ListFormat("es").format(sinHechos)}.
            </p>
          ) : null}
        </>
      )}
    </Bloque>
  );
}

export function BloqueCompetencia({ pursuit }: { pursuit: Pursuit }) {
  const consulta = useCompetenciaEsperada(pursuit.licitacion_id);
  const datos = consulta.data;
  const n = datos?.ofertas.estimacion ?? null;
  const segmento = datos?.ofertas.estimacion_nivel === "organo_cpv4" ? datos.ofertas.organo_cpv4 : datos?.ofertas.cpv4;
  const rivales = (datos?.rivales.items ?? []).slice(0, MAX_RIVALES);
  const incumbente = datos?.incumbente;
  const mediaGlobal = datos?.ofertas.estimacion_nivel === "global";

  return (
    <Bloque
      pregunta="¿Contra quién?"
      conclusion={
        n == null || mediaGlobal
          ? "No hay dato de cuántos se presentarán"
          : n === 1
            ? "Se espera una sola oferta"
            : `Se esperan unas ${formatNumber(n)} ofertas`
      }
      consulta={consulta}
      origen={
        datos?.rivales.nivel
          ? `Cuota sobre lo adjudicado en ${describirSegmento(datos.rivales.nivel, datos.cpv4, datos.ccaa)}, últimos ${datos.rivales.ventana_meses} meses.${datos.rivales.muestra_suficiente ? "" : " Muestra corta."}`
          : undefined
      }
    >
      {n == null && datos?.ofertas.sin_datos ? (
        <p className="text-tf-lede text-muted-foreground font-normal">{datos.ofertas.sin_datos}</p>
      ) : n != null && mediaGlobal ? (
        <p className="text-tf-lede text-muted-foreground font-normal">
          {datos?.cpv4 ? "El CPV no tiene muestra propia" : "El expediente no publica CPV"}. La media de todo el mercado
          es de unas {formatNumber(n)} {n === 1 ? "oferta" : "ofertas"}.
        </p>
      ) : segmento ? (
        <div>
          <RepartoOfertas segmento={segmento} className="h-3" />
          <p className="text-tf-body text-muted-foreground mt-2">
            {formatPercent(segmento.pct_oferta_unica, 0)} de los expedientes parecidos se cerró con una sola oferta.
          </p>
        </div>
      ) : null}
      <p className="text-tf-lede font-normal">
        {incumbente ? (
          <>
            Lo tiene hoy{" "}
            <strong className="font-semibold">
              {incumbente.es_propia
                ? "tu organización"
                : (incumbente.adjudicatario ?? "un adjudicatario sin nombre publicado")}
            </strong>
            {incumbente.baja_pct != null ? `, que lo ganó con una baja del ${formatPercent(incumbente.baja_pct)}` : ""}.
          </>
        ) : (
          "No consta un contrato anterior con el mismo objeto."
        )}
      </p>
      {rivales.length > 0 ? (
        <ul aria-label="Quién gana en este segmento" className="space-y-3">
          {rivales.map((rival, i) => (
            <li key={`${rival.empresa_id ?? rival.nombre}-${i}`}>
              <div className="text-tf-lede flex items-baseline gap-3 font-normal">
                <span className="min-w-0 flex-1 truncate">{rival.nombre}</span>
                <span className="tf-tnum font-semibold">{formatPercent(rival.cuota_pct, 0)}</span>
              </div>
              <BarraPct pct={rival.cuota_pct} className="mt-1.5" />
            </li>
          ))}
        </ul>
      ) : datos?.rivales.sin_datos ? (
        <p className="text-tf-body text-muted-foreground">{datos.rivales.sin_datos}</p>
      ) : null}
    </Bloque>
  );
}

const ESCENARIO: Record<PriceScenario["name"], string> = {
  defensivo: "Defensivo",
  central: "Central",
  competitivo: "Competitivo",
};

export function BloquePrecio({ pursuit }: { pursuit: Pursuit }) {
  const loteRetirado = pursuit.lote_numero != null && pursuit.lote_id == null;
  const consulta = usePriceScenarios(pursuit.licitacion_id, pursuit.lote_id, { enabled: !loteRetirado });
  const datos = consulta.data;
  if (loteRetirado) {
    return <Bloque pregunta="¿A qué precio?" conclusion={`El lote ${pursuit.lote_numero} ya no figura publicado`} />;
  }
  if (datos && datos.tender_amount_eur > 0 && datos.tender_amount_base !== "sin_iva") {
    return (
      <Bloque pregunta="¿A qué precio?" conclusion="No consta el presupuesto sin IVA" consulta={consulta}>
        <p className="text-tf-lede text-muted-foreground font-normal">Sin esa base no se calculan precios ni bajas.</p>
      </Bloque>
    );
  }
  const escenarios = datos?.scenarios ?? [];
  const central = escenarios.find((e) => e.name === "central");
  const tope = Math.max(...escenarios.map((e) => e.discount), 0);
  const sinImporte = datos != null && datos.tender_amount_eur <= 0;
  // Sin 8 casos del mismo CPV el backend compara con contratos de cualquier
  // objeto, y ahí una muestra grande no hace comparables las adjudicaciones.
  const mismoObjeto = datos?.cohort?.includes("cpv4") ?? false;
  const orientativo = !mismoObjeto || datos?.sample_quality === "insuficiente";

  return (
    <Bloque
      pregunta="¿A qué precio?"
      conclusion={
        central
          ? orientativo
            ? "No hay bastantes adjudicaciones parecidas"
            : `La oferta central baja un ${formatPercent(central.discount * 100)}`
          : sinImporte
            ? "Falta el importe para calcularlo"
            : "No hay adjudicaciones comparables"
      }
      consulta={consulta}
      origen={
        datos && central
          ? `Bajas observadas, sobre ${formatCompactCurrency(datos.tender_amount_eur)}. Comparables por: ${criteriosDeCohorte(datos.cohort).join(" · ")}. Muestra ${datos.sample_quality}.`
          : undefined
      }
    >
      {central && orientativo ? (
        <p className="text-tf-lede text-muted-foreground font-normal">
          {mismoObjeto
            ? "Son muy pocos casos: toma estos precios como orientación."
            : "Estos precios salen de contratos de cualquier objeto: tómalos como orientación."}
        </p>
      ) : null}
      {central ? (
        <ul aria-label="Escenarios de precio" className="space-y-4">
          {escenarios.map((e) => (
            <li key={e.name}>
              <div className="text-tf-lede flex items-baseline gap-3 font-normal">
                <span className="flex-1">{ESCENARIO[e.name]}</span>
                <span className="tf-tnum text-muted-foreground">−{formatPercent(e.discount * 100)}</span>
                <span className="tf-tnum font-semibold">{formatCurrency(e.price_eur)}</span>
              </div>
              <BarraPct pct={tope > 0 ? (e.discount / tope) * 100 : 0} className="mt-1.5" />
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-tf-lede text-muted-foreground font-normal">
          {sinImporte
            ? `${pursuit.lote_id != null ? "El lote" : "El expediente"} no publica importe, y las bajas se aplican sobre él.`
            : "Sin bajas parecidas publicadas, el precio lo fija el equipo."}
        </p>
      )}
    </Bloque>
  );
}
