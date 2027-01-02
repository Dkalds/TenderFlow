"use client";

import * as React from "react";
import { PanelEmpty, PanelError, SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ERROR_CAMPO, ETIQUETA_CAMPO } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Th } from "@/components/ui/table";
import { useCompetenciaEsperada } from "@/hooks/use-competencia-esperada";
import { type SimulacionPrecio, useSimuladorPrecio } from "@/hooks/use-simulador-precio";
import { type TenderFactSheetRecord, useTenderFactSheet } from "@/hooks/use-tender-fact-sheet";
import { registrarEvento } from "@/lib/analytics";
import type { PriceScenariosResult } from "@/lib/api-types";
import { cn, formatNumber, formatPercent } from "@/lib/utils";

/**
 * F2.2 — simulador de puntuación de la oferta.
 *
 * Dos lecturas de la misma ruta: la tabla de escenarios de referencia (la que
 * la API simula sin parámetros) y, cuando el usuario escribe su baja, la
 * simulación de **esa** baja contra la del rival. Separadas porque el hueco
 * que calcula la API es el de la mejor baja simulada: con los cinco escenarios
 * dentro, compararía siempre el 25 % con el rival, que no es lo que nadie está
 * considerando.
 *
 * Nada se calcula aquí. Puntos, temeridad y hueco vienen de la API; sin
 * fórmula extraída la pantalla dice por qué y no enseña cifras (ADR-014).
 *
 * La baja del rival se puede tomar de tres referencias publicadas, no
 * inventadas: el p90 de los contratos parecidos, la baja con la que el incumbente
 * ganó el contrato anterior y la baja típica del ganador en el segmento (las
 * dos últimas, de la competencia esperada de la ficha).
 */

const FORMULAS: Record<string, string> = {
  // El tipo se llama `proporcional_inversa` por historia; lo que calcula es
  // proporcional a la baja. La inversa al precio es `inversa_precio`.
  proporcional_inversa: "Proporcional a la baja",
  inversa_precio: "Proporcionalidad inversa al precio",
  lineal_por_tramos: "Lineal por tramos",
  con_umbral_temeridad: "Con umbral de temeridad",
  otra: "Otra fórmula",
};

/** Un texto por motivo: «no disponible» a secas no dice qué hacer. */
export const MOTIVOS_SIN_CALCULO: Record<NonNullable<SimulacionPrecio["sin_calculo"]>, string> = {
  sin_formula:
    "Fórmula no encontrada en el pliego. Sin ella el simulador no calcula: revisa el criterio de precio en el pliego.",
  formula_no_calculable: "El pliego publica una fórmula de precio que el simulador no sabe calcular.",
  sin_puntos_de_precio:
    "El pliego no dice cuántos puntos reparte el precio y no consta su peso: sin ese máximo no hay puntos que simular.",
};

/** Con un lote, el pliego puede traer la fórmula de otros: no es que no la haya. */
const porQueNoCalcula = (motivo: NonNullable<SimulacionPrecio["sin_calculo"]>, lote: string | null) =>
  motivo === "sin_formula" && lote
    ? `No hemos encontrado en el pliego la fórmula de precio del lote ${lote}. Sin ella el simulador no calcula: revisa el criterio de precio en el pliego.`
    : MOTIVOS_SIN_CALCULO[motivo];

type FormulaTelemetria =
  "proporcional_inversa" | "inversa_precio" | "lineal_por_tramos" | "con_umbral_temeridad" | "otra" | "sin_formula";

function formulaParaTelemetria(tipo: string | null | undefined): FormulaTelemetria {
  if (!tipo) return "sin_formula";
  return tipo in FORMULAS ? (tipo as FormulaTelemetria) : "otra";
}

/**
 * F2.4 — ¿el pliego trae tarifas con las que la API puede dar margen?
 * Hace falta tarifa **y** horas (la misma condición que `margen_implicito`).
 * Sin ficha cargada no se sabe, y no se manda: un «no» por defecto mediría la
 * latencia de la ficha, no los pliegos.
 */
export function conTarifas(ficha: TenderFactSheetRecord | undefined): "si" | "no" | undefined {
  if (!ficha) return undefined;
  const tarifas = ficha.facts?.rate_cards ?? [];
  return tarifas.some((t) => t.max_rate_eur_hour != null && t.estimated_hours != null) ? "si" : "no";
}

/** «12», «12,5» o «12.5» → 0.125. Fuera de 0–100 o ilegible → `null`. */
export function parsearBajaPct(texto: string): number | null {
  const limpio = texto.trim().replace("%", "").replace(",", ".");
  if (limpio === "") return null;
  const n = Number(limpio);
  if (!Number.isFinite(n) || n < 0 || n > 100) return null;
  return Math.round(n * 100) / 10_000;
}

const pctDe = (fraccion: number) => formatPercent(fraccion * 100);
/** Un porcentaje (14.25) como lo teclearía alguien en el campo: «14,3». */
const textoDePorcentaje = (pct: number) => String(Math.round(pct * 10) / 10).replace(".", ",");
/** Los puntos vienen redondeados a dos decimales por la API. */
const puntos = (n: number) => formatNumber(n);

function Hueco({ hueco }: { hueco: number }) {
  if (hueco === 0) return <>Empatas en puntos de precio con el rival.</>;
  if (hueco > 0) return <>Sacas {puntos(hueco)} puntos de precio al rival.</>;
  return (
    <>
      Te faltan <strong>{puntos(-hueco)} puntos</strong> de precio frente al rival: habría que compensarlos en juicio de
      valor.
    </>
  );
}

/** De qué fórmula salen los puntos, si el pliego trae varias o la que trae es de un lote. */
function queFormula({ lote_numero, otras_formulas = 0 }: SimulacionPrecio, pedido: string | null): string | null {
  // El rótulo es el del pliego, que puede traer la palabra: «Lote 2».
  const suyo = pedido ? null : lote_numero?.replace(/^lotes?\s+/i, "");
  const cual = suyo ? `la del lote ${suyo}` : "la primera";
  if (otras_formulas === 0) return suyo ? `Es la fórmula del lote ${suyo}.` : null;
  return `El pliego da ${otras_formulas + 1} fórmulas de precio${pedido ? " para este lote" : ""}: usamos ${cual}.`;
}

/** `parecidos` son los comparables que enseña la pantalla: con `lote`, los del lote. */
export function SimuladorPuntuacion({
  licitacionId,
  lote = null,
  parecidos,
}: {
  licitacionId: string;
  /** El de la oportunidad. En la ficha, que es del expediente entero, no hay. */
  lote?: string | null;
  parecidos: PriceScenariosResult | undefined;
}) {
  const referencia = useSimuladorPrecio(licitacionId, lote);
  // F2.4 — sólo para `con_tarifas`: la misma clave que la ficha del pliego del
  // inspector, así que casi siempre ya está en caché.
  const { data: ficha } = useTenderFactSheet(licitacionId);
  const [propiaTexto, setPropiaTexto] = React.useState("");
  const [rivalTexto, setRivalTexto] = React.useState("");
  const [mediaTexto, setMediaTexto] = React.useState("");
  const [enviada, setEnviada] = React.useState<{
    propia: number;
    rival: number | null;
    media: number | null;
  } | null>(null);
  const idPropia = React.useId();
  const idRival = React.useId();
  const idMedia = React.useId();
  const idError = React.useId();

  const propia = parsearBajaPct(propiaTexto);
  const rivalValida = rivalTexto.trim() === "" || parsearBajaPct(rivalTexto) != null;
  const mediaValida = mediaTexto.trim() === "" || parsearBajaPct(mediaTexto) != null;
  const errorForm =
    propiaTexto.trim() !== "" && propia == null
      ? "Tu baja tiene que ser un porcentaje entre 0 y 100."
      : !rivalValida
        ? "La baja del rival tiene que ser un porcentaje entre 0 y 100."
        : !mediaValida
          ? "La baja media tiene que ser un porcentaje entre 0 y 100."
          : null;

  const propio = useSimuladorPrecio(
    enviada ? licitacionId : null,
    lote,
    enviada ? [enviada.propia] : [],
    enviada?.rival ?? null,
    enviada?.media ?? null,
  );

  // Telemetría una vez por simulación con respuesta, no por pulsación.
  const emitida = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (!enviada || !propio.data || propio.isPlaceholderData) return;
    const clave = `${enviada.propia}|${enviada.rival}|${enviada.media}`;
    if (emitida.current === clave) return;
    emitida.current = clave;
    const tarifas = conTarifas(ficha);
    registrarEvento("simulador_usado", {
      formula_tipo: formulaParaTelemetria(propio.data.formula_tipo),
      ...(tarifas ? { con_tarifas: tarifas } : {}),
    });
  }, [enviada, propio.data, propio.isPlaceholderData, ficha]);

  const p90 = parecidos?.sample_quality === "insuficiente" ? null : (parecidos?.distribution?.p90_discount ?? null);
  // Misma clave que el bloque «Competencia esperada» de la ficha: casi siempre
  // ya está en caché. Un fallo aquí solo quita los atajos.
  const { data: competencia } = useCompetenciaEsperada(licitacionId);
  const incumbente = competencia?.incumbente;
  // La baja del contrato anterior es la del rival solo si no lo ganó tu
  // organización: contra ti mismo no se compite.
  const bajaIncumbente = incumbente && !incumbente.es_propia ? (incumbente.baja_pct ?? null) : null;
  const bajaGanador = competencia?.puja?.baja_ganadora_mediana_pct ?? null;
  const data = referencia.data;
  const formula = data && queFormula(data, lote);
  // Sin rival, la API reparte los puntos como si la mejor oferta fuese la tuya.
  const sinRival = propio.data?.baja_mejor_oferta != null && propio.data.baja_referencia == null;

  const simular = (event: React.FormEvent) => {
    event.preventDefault();
    if (propia == null || errorForm) return;
    setEnviada({
      propia,
      rival: parsearBajaPct(rivalTexto),
      // Solo pesa si el pliego mide la temeridad sobre la media.
      media: data?.temeridad_sobre_media ? parsearBajaPct(mediaTexto) : null,
    });
  };

  return (
    <section aria-labelledby={`${idPropia}-titulo`} className="space-y-3">
      <SectionTitle as="h3" id={`${idPropia}-titulo`}>
        Simulador de puntuación del precio
      </SectionTitle>

      {referencia.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : referencia.error ? (
        <PanelError
          variant="inline"
          className="py-0"
          title="No se pudo consultar el simulador"
          error={referencia.error}
          onRetry={() => void referencia.refetch()}
        />
      ) : !data ? null : data.sin_calculo ? (
        <PanelEmpty size="linea" title="Sin puntos que simular" hint={porQueNoCalcula(data.sin_calculo, lote)} />
      ) : (
        <>
          <div className="text-tf-meta text-muted-foreground flex flex-wrap items-center gap-1.5">
            {data.formula_tipo && (
              <Badge variant="secondary" size="sm">
                {FORMULAS[data.formula_tipo] ?? data.formula_tipo}
              </Badge>
            )}
            {data.puntos_precio != null && (
              <span>
                El precio reparte {puntos(data.puntos_precio)} puntos
                {data.puntos_precio_origen === "pliego"
                  ? " (leídos del pliego)"
                  : data.puntos_precio_origen === "peso_precio"
                    ? data.peso_de_ted
                      ? " (inferidos del peso del precio del anuncio TED vinculado)"
                      : " (inferidos del peso del precio que publica el anuncio oficial: el pliego no publica los puntos)"
                    : ""}
                .
              </span>
            )}
            {formula && <span>{formula}</span>}
          </div>

          {data.temeridad_sobre_media && (
            <p className="text-tf-meta text-muted-foreground">
              El pliego mide la temeridad sobre la baja media de las ofertas (art. 85 RGLCAP): indica la media que
              esperas para saber desde qué baja habría que justificarla.
            </p>
          )}

          <table className="text-tf-body w-full">
            {data.baja_mejor_oferta == null ? (
              <caption className="sr-only">Puntos de precio por baja de referencia</caption>
            ) : (
              <caption className="text-tf-meta text-muted-foreground pb-1 text-left">
                Lo que da cada baja si la mejor oferta baja un {pctDe(data.baja_mejor_oferta)}.
              </caption>
            )}
            <thead>
              <tr className="border-divider border-b text-left">
                <Th className="py-1.5">Baja</Th>
                <Th className="py-1.5">Puntos de precio</Th>
                <th scope="col" className="py-1.5">
                  <span className="sr-only">Temeridad</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {(data.escenarios ?? []).map((escenario) => (
                <tr key={escenario.baja} className="border-divider-subtle border-b last:border-b-0">
                  <td className="tf-tnum py-1.5">{pctDe(escenario.baja)}</td>
                  <td className="tf-tnum py-1.5 font-medium">
                    {puntos(escenario.puntos)}
                    {data.puntos_precio != null && (
                      <span className="text-muted-foreground"> / {puntos(data.puntos_precio)}</span>
                    )}
                  </td>
                  <td className="py-1.5 text-right">
                    {escenario.temeraria && (
                      <Badge variant="warning" size="sm">
                        Temeraria
                      </Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <form onSubmit={simular} className="border-divider space-y-2 rounded-md border p-3" noValidate>
            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <label htmlFor={idPropia} className={ETIQUETA_CAMPO}>
                  Tu baja (%)
                </label>
                <Input
                  id={idPropia}
                  inputMode="decimal"
                  placeholder="p. ej. 12"
                  value={propiaTexto}
                  onChange={(e) => setPropiaTexto(e.target.value)}
                  aria-invalid={propiaTexto.trim() !== "" && propia == null}
                  aria-describedby={errorForm ? idError : undefined}
                />
              </div>
              <div className="space-y-1">
                <label htmlFor={idRival} className={ETIQUETA_CAMPO}>
                  Baja del rival (%)
                </label>
                <Input
                  id={idRival}
                  inputMode="decimal"
                  placeholder="Opcional"
                  value={rivalTexto}
                  onChange={(e) => setRivalTexto(e.target.value)}
                  aria-invalid={!rivalValida}
                  aria-describedby={errorForm ? idError : undefined}
                />
              </div>
              {data.temeridad_sobre_media && (
                <div className="space-y-1">
                  <label htmlFor={idMedia} className={ETIQUETA_CAMPO}>
                    Baja media esperada (%)
                  </label>
                  <Input
                    id={idMedia}
                    inputMode="decimal"
                    placeholder="Opcional"
                    value={mediaTexto}
                    onChange={(e) => setMediaTexto(e.target.value)}
                    aria-invalid={!mediaValida}
                    aria-describedby={errorForm ? idError : undefined}
                  />
                </div>
              )}
            </div>
            {(p90 != null || bajaIncumbente != null || bajaGanador != null) && (
              <div className="flex flex-col items-start gap-1">
                {p90 != null && (
                  <button
                    type="button"
                    className="text-tf-meta text-primary min-h-6 text-left font-medium hover:underline"
                    onClick={() => setRivalTexto(textoDePorcentaje(p90 * 100))}
                  >
                    Usar como rival la baja que solo superó 1 de cada 10 ({pctDe(p90)})
                  </button>
                )}
                {bajaIncumbente != null && (
                  <button
                    type="button"
                    className="text-tf-meta text-primary min-h-6 text-left font-medium hover:underline"
                    onClick={() => setRivalTexto(textoDePorcentaje(bajaIncumbente))}
                  >
                    Usar como rival la baja del incumbente ({formatPercent(bajaIncumbente)})
                  </button>
                )}
                {bajaGanador != null && (
                  <button
                    type="button"
                    className="text-tf-meta text-primary min-h-6 text-left font-medium hover:underline"
                    onClick={() => setRivalTexto(textoDePorcentaje(bajaGanador))}
                  >
                    Usar como rival la baja típica del ganador ({formatPercent(bajaGanador)})
                  </button>
                )}
              </div>
            )}
            {errorForm && (
              // Un solo error para los dos campos (los dos lo citan en
              // `aria-describedby`), así que aquí sí es una región viva.
              <p id={idError} role="alert" className={ERROR_CAMPO}>
                {errorForm}
              </p>
            )}
            <Button type="submit" size="sm" variant="outline" disabled={propia == null || Boolean(errorForm)}>
              Simular
            </Button>
          </form>

          {enviada &&
            (propio.isError ? (
              <PanelError
                variant="inline"
                className="py-0"
                title="No se pudo simular tu baja"
                error={propio.error}
                onRetry={() => void propio.refetch()}
              />
            ) : propio.isPending || (propio.isPlaceholderData && !propio.data) ? (
              <p role="status" className="text-tf-meta text-muted-foreground">
                Calculando…
              </p>
            ) : propio.data ? (
              <div className="space-y-1">
                {propio.isPlaceholderData && (
                  <p role="status" className="text-tf-meta text-muted-foreground">
                    Calculando… (resultado de la simulación anterior)
                  </p>
                )}
                {propio.data.sin_calculo ? (
                  <div
                    aria-busy={propio.isPlaceholderData || undefined}
                    className={cn(propio.isPlaceholderData && "opacity-50")}
                  >
                    <PanelEmpty
                      size="linea"
                      title="Sin puntos que simular"
                      hint={porQueNoCalcula(propio.data.sin_calculo, lote)}
                    />
                  </div>
                ) : (
                  <p
                    aria-live="polite"
                    aria-busy={propio.isPlaceholderData || undefined}
                    className={cn("text-tf-body leading-relaxed", propio.isPlaceholderData && "opacity-50")}
                  >
                    {propio.data.escenarios?.map((e) => (
                      <span key={e.baja}>
                        Con una baja del {pctDe(e.baja)} obtienes <strong>{puntos(e.puntos)}</strong>
                        {propio.data.puntos_precio != null && ` de ${puntos(propio.data.puntos_precio)}`} puntos de
                        precio{sinRival && " si nadie baja más que tú"}.
                        {e.temeraria && " Cae en temeridad: habría que justificarla."}{" "}
                      </span>
                    ))}
                    {propio.data.temeridad_sobre_media &&
                      propio.data.baja_media != null &&
                      propio.data.umbral_temeridad != null && (
                        <>
                          Con una baja media del {pctDe(propio.data.baja_media)}, es temeraria la baja por encima del{" "}
                          {pctDe(propio.data.umbral_temeridad)}.{" "}
                        </>
                      )}
                    {propio.data.hueco_vs_referencia != null && <Hueco hueco={propio.data.hueco_vs_referencia} />}
                  </p>
                )}
              </div>
            ) : null)}
        </>
      )}
    </section>
  );
}
