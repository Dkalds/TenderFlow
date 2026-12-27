"use client";

import * as React from "react";
import { useParams } from "next/navigation";
import { Check, ShieldAlert } from "lucide-react";
import { Aviso, Panel, PanelEmpty, PanelError, ROTULO_DATO, SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { TarifasPresupuesto } from "@/components/pliego/tarifas-presupuesto";
import { ConfirmarSinIva } from "@/components/pursuits/confirmar-sin-iva";
import { useCompetenciaEsperada } from "@/hooks/use-competencia-esperada";
import { usePriceScenarios } from "@/hooks/use-price-scenarios";
import { usePursuit } from "@/hooks/use-pursuits";
import { criteriosDeCohorte } from "@/lib/cohorte-precio";
import { formatCurrency, formatPercent } from "@/lib/utils";

const names = {
  defensivo: "Defensivo",
  central: "Central",
  competitivo: "Competitivo",
} as const;

// Formato compartido: ver `no-restricted-syntax` en eslint.config.mjs.
const eur = (value: number): string => formatCurrency(value);

const percent = (value: number): string => formatPercent(value * 100);

/**
 * Escenarios de precio de la oportunidad abierta.
 *
 * Si la oportunidad se abrió **por lote** (S3.1), el precio que hay que
 * proponer es el de ese lote: el panel pide su escenario, no el del expediente
 * completo. `loteId` explícito manda; cuando no se pasa, el lote sale del
 * pursuit de la ruta, que ya está en la caché de react-query porque la página
 * no llega a renderizar esta pestaña hasta tenerlo (misma clave: no hay segunda
 * llamada).
 *
 * `loteId === null` es distinto de `undefined`: null significa «el expediente
 * entero, y lo sé», y no dispara la resolución por ruta.
 *
 * Con `onUsarPrecio`, cada escenario ofrece fijarse como oferta prevista. La
 * pestaña calculaba tres precios y el único sitio donde anotar uno era el
 * formulario completo de otra pestaña, a mano y sin copiar. La oferta prevista
 * va sin IVA y el escenario hereda la base del presupuesto (ADR-032): si no
 * consta, se pregunta antes de guardar; si lleva IVA, no se ofrece.
 *
 * Si la ficha estima cuántas ofertas recibirá el expediente (la competencia
 * esperada, el mismo hook que su bloque), el panel ofrece acotar la cohorte a
 * adjudicaciones con una competencia parecida. Es opcional y se ve: la API
 * solo la usa si con ella quedan comparables suficientes, y cuando no, se dice.
 */
export function PriceScenariosPanel({
  licitacionId,
  loteId,
  loteNumero,
  ofertaPrevista,
  onUsarPrecio,
  usando = false,
}: {
  licitacionId: string;
  loteId?: number | null;
  loteNumero?: string | null;
  /** La oferta prevista de la oportunidad, para marcar el escenario que ya lo es. */
  ofertaPrevista?: number | null;
  onUsarPrecio?: (precio: number) => void;
  usando?: boolean;
}) {
  const params = useParams<{ id: string }>();
  const pursuitId = params?.id ?? null;
  const explicito = loteId !== undefined;
  const pursuit = usePursuit(explicito ? null : pursuitId);
  const lote = explicito ? (loteId ?? null) : (pursuit.data?.lote_id ?? null);
  const numero = explicito ? (loteNumero ?? null) : (pursuit.data?.lote_numero ?? null);
  // Mientras no se sepa si hay lote no se pide nada: pedir el del expediente y
  // sustituirlo por el del lote es enseñar un precio equivocado y corregirlo a
  // la vista del usuario.
  const resolviendo = !explicito && pursuitId !== null && pursuit.isPending;
  const competencia = useCompetenciaEsperada(licitacionId);
  const estimacion = competencia.data?.ofertas.estimacion ?? null;
  const [acotar, setAcotar] = React.useState(false);
  /** El precio pulsado, a la espera de que alguien confirme que va sin IVA. */
  const [porConfirmar, setPorConfirmar] = React.useState<number | null>(null);
  const pulsado = React.useRef<HTMLButtonElement | null>(null);
  const query = usePriceScenarios(licitacionId, lote, {
    enabled: !resolviendo,
    competencia: acotar ? estimacion : null,
  });

  if (resolviendo || query.isLoading) {
    return <Skeleton className="h-56 w-full rounded-xl" />;
  }
  if (query.error) {
    return (
      <Panel>
        <SectionTitle>Escenarios de precio</SectionTitle>
        {/* Un fallo no es «sin comparables»: eso llega como una lista vacía y
            tiene su propio vacío más abajo. */}
        <PanelError
          variant="inline"
          title="No se pudieron cargar los escenarios de precio"
          error={query.error}
          onRetry={() => void query.refetch()}
        />
      </Panel>
    );
  }

  const data = query.data;
  if (!data) return null;
  // El coste y la fuente son los mismos en los tres escenarios (sólo cambia el
  // precio): se dicen una vez bajo la rejilla.
  const margen = data.scenarios?.find((s) => s.margen_implicito)?.margen_implicito ?? null;
  const qualityVariant =
    data.sample_quality === "robusta"
      ? "success"
      : data.sample_quality === "indicativa"
        ? "warning"
        : "neutral";
  const criterios = criteriosDeCohorte(data.cohort);
  // La API acota por competencia solo si con ella quedan comparables; si no,
  // cae a una cohorte sin esa dimensión y lo dice en `cohort`.
  const acotadaDeVerdad = (data.cohort ?? []).includes("competencia");

  return (
    <Panel>
      <SectionTitle
        hint={
          <span className="flex flex-wrap items-center gap-1.5">
            {lote != null && <Badge variant="outline">Lote {numero ?? lote}</Badge>}
            <Badge variant={qualityVariant}>Muestra {data.sample_quality}</Badge>
          </span>
        }
      >
        Escenarios de precio
      </SectionTitle>
      <p className="text-muted-foreground mb-3 text-tf-meta">
        {lote != null
          ? `Cuantiles de bajas observadas, sobre el presupuesto del lote ${numero ?? lote}.`
          : "Cuantiles de bajas observadas en adjudicaciones comparables."}
      </p>

      {estimacion != null && (
        <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <Button
            type="button"
            size="sm"
            variant={acotar ? "secondary" : "outline"}
            aria-pressed={acotar}
            onClick={() => setAcotar((actual) => !actual)}
          >
            {acotar
              ? `Acotado a la competencia esperada (~${estimacion} ofertas)`
              : `Acotar a la competencia esperada (~${estimacion} ofertas)`}
          </Button>
          {acotar && !query.isPlaceholderData && !acotadaDeVerdad && (
            <p role="status" className="text-muted-foreground text-tf-meta">
              No hay bastantes adjudicaciones con esa competencia: los escenarios no la usan.
            </p>
          )}
        </div>
      )}

      <div
        className={query.isPlaceholderData ? "space-y-3 opacity-60" : "space-y-3"}
        aria-busy={query.isPlaceholderData || undefined}
      >
        {/* El lote se abrió, pero el pliego ya no lo publica: el `lote_id` que
            resuelve la API viene NULL y sólo sobrevive su número (v110).
            Los escenarios son entonces los del expediente, y decirlo es más
            barato que dejar que alguien fije un precio creyendo otra cosa. */}
        {lote == null && numero != null && (
          <Aviso tone="info" role="note">
            El lote {numero} ya no figura publicado; estos escenarios son del expediente completo.
          </Aviso>
        )}
        {onUsarPrecio && data.tender_amount_base === "con_iva" && Boolean(data.scenarios?.length) && (
          <Aviso tone="warning" role="note">
            Estos precios llevan IVA, como el presupuesto del expediente. La oferta prevista va sin IVA: calcúlala y
            anótala tú.
          </Aviso>
        )}
        {data.scenarios?.length ? (
          <div className="grid gap-3 md:grid-cols-3">
            {data.scenarios.map((scenario) => {
              // En euros enteros: es lo que se ve en la tarjeta, y una oferta
              // prevista con céntimos de un cuantil sería precisión inventada.
              const precio = Math.round(scenario.price_eur);
              const esLaPrevista = ofertaPrevista != null && Math.abs(ofertaPrevista - precio) < 1;
              return (
                <div key={scenario.name} className="border-divider bg-background rounded-xl border p-3.5">
                  <p className={ROTULO_DATO}>{names[scenario.name]}</p>
                  <p className="tf-tnum mt-1.5 text-tf-title font-semibold">{eur(scenario.price_eur)}</p>
                  <p className="text-primary mt-1 text-tf-meta font-medium">Baja {percent(scenario.discount)}</p>
                  {/* F2.4 — sólo cuando el pliego publica tarifas y horas; la
                      API lo calcula y declara la fuente. */}
                  {scenario.margen_implicito && (
                    <p className="mt-2 text-tf-meta">
                      Margen techo{" "}
                      <span className="tf-tnum font-semibold">{eur(scenario.margen_implicito.margen_eur)}</span>
                      {scenario.margen_implicito.margen_pct != null && (
                        <span className="text-muted-foreground">
                          {" "}
                          ({percent(scenario.margen_implicito.margen_pct)})
                        </span>
                      )}
                    </p>
                  )}
                  <p className="text-muted-foreground mt-1.5 text-tf-micro">{scenario.basis}</p>
                  {onUsarPrecio ? (
                    data.tender_amount_base === "con_iva" ? (
                      esLaPrevista && (
                        <p className="text-warning mt-2.5 text-tf-meta font-medium">
                          Tu oferta prevista es este precio, con IVA: corrígela.
                        </p>
                      )
                    ) : esLaPrevista ? (
                      <p className="text-success mt-2.5 inline-flex items-center gap-1 text-tf-micro font-semibold">
                        <Check className="h-3 w-3" aria-hidden="true" />
                        Es la oferta prevista
                      </p>
                    ) : (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="mt-2.5"
                        disabled={usando}
                        aria-label={`Usar el escenario ${names[scenario.name].toLowerCase()}, ${eur(precio)}, como oferta prevista`}
                        onClick={(evento) => {
                          if (data.tender_amount_base === "sin_iva") {
                            onUsarPrecio(precio);
                            return;
                          }
                          pulsado.current = evento.currentTarget;
                          setPorConfirmar(precio);
                        }}
                      >
                        Usar como oferta prevista
                      </Button>
                    )
                  ) : null}
                </div>
              );
            })}
          </div>
        ) : (
          <PanelEmpty
            size="sm"
            title="Sin comparables suficientes"
            hint="Hacen falta más adjudicaciones parecidas para proponer escenarios de precio."
          />
        )}
        {margen && (
          <p className="text-muted-foreground text-tf-micro">
            Coste estimado {eur(margen.coste_estimado_eur)} con {margen.perfiles} perfil
            {margen.perfiles === 1 ? "" : "es"}. {margen.fuente}
          </p>
        )}
        {lote == null && <TarifasPresupuesto licitacionId={licitacionId} />}
        <div className="text-muted-foreground flex flex-wrap gap-x-5 gap-y-1 text-tf-micro">
          <span>Muestra de {data.distribution?.n ?? 0} adjudicaciones</span>
          <span>
            {criterios.length ? `Comparables por: ${criterios.join(" · ")}` : "Sin cohorte comparable"}
          </span>
        </div>
        <Aviso tone="warning" icon={ShieldAlert} role="note">
          <p>{data.disclaimer}</p>
          {!data.win_probability_gate?.available && (
            <p className="mt-1 font-medium">
              Todavía no calculamos la probabilidad de ganar: hace falta un histórico de resultados
              propios y comprobar que acierta antes de publicarla.
            </p>
          )}
        </Aviso>
      </div>
      <ConfirmarSinIva
        precio={porConfirmar}
        onCancelar={() => setPorConfirmar(null)}
        onConfirmar={(precio) => {
          onUsarPrecio?.(precio);
          setPorConfirmar(null);
        }}
        volverA={pulsado}
      />
    </Panel>
  );
}
