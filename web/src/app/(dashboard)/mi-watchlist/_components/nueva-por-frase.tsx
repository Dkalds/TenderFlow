"use client";

/**
 * Una regla nueva: se escribe con palabras y, mientras, se ve qué se ha entendido,
 * qué entraría hoy y cuántas por semana. Encenderla es lo único que queda.
 *
 * Quien prefiera los campos, o necesite un CPV, sigue en el formulario con lo ya
 * entendido puesto.
 */

import { useId, useState } from "react";
import type * as React from "react";
import { FraseBanda } from "@/components/layout/banda";
import { PanelEmpty, PanelTitle, Segmented, SUPERFICIE_PANEL } from "@/components/console/panel";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { MemoriaDibujo } from "@/hooks/use-valores-animados";
import { ApiError } from "@/lib/api-client";
import { cn, formatDate, formatNumber } from "@/lib/utils";
import { usePreviaDeFrase } from "../_hooks/use-previa-de-frase";
import type { PreviewRegla } from "../_hooks/use-preview-regla";
import { nombreDeRegla, ruleToBody } from "../_hooks/use-watchlist-rules";
import { FREQ_CORTA } from "../_hooks/watchlist-rule-options";
import type { ApiRule, CatalogosCodificados, Frequency, RuleBody } from "../_hooks/watchlist-rule-types";
import { fraseDeVigilancia, prefillDeRegla, puntoDe } from "../_lib/vigilancia";
import { CriteriosDeRegla } from "./criterios-regla";
import { FaroDibujo } from "./faro/faro-dibujo";
import { FilaLicitacion } from "./fila-licitacion";

const EJEMPLOS = ["SAP en Cataluña", "Microsoft en Andalucía", "Ciberseguridad en Madrid"];

/** Un solo haz, algo más cerrado que el conjunto de las reglas: deja sitio a la cifra. */
const ABERTURA_SOLO = 0.216;

const enfocar = (nodo: HTMLElement | null) => nodo?.focus();

/** Cuántas por semana, de media. */
function ritmo({ media_semanal: media, ruido_alto: ruido }: PreviewRegla): string {
  const texto = media < 1 ? "Menos de una por semana" : `Unas ${formatNumber(Math.round(media))} por semana`;
  return ruido ? `${texto}. Son muchas: acótala.` : texto;
}

export function NuevaPorFrase({
  catalogos,
  onEncender,
  onMasCriterios,
  onCancelar,
  enfocada = false,
  faro,
  children,
}: {
  catalogos: CatalogosCodificados;
  onEncender: (body: RuleBody, ruido: "si" | "no") => Promise<unknown>;
  /** Sigue en el formulario completo, con lo entendido hasta aquí. */
  onMasCriterios: (prefill: string | null) => void;
  /** Sin él no se puede salir: aún no hay ninguna regla y es lo que toca hacer. */
  onCancelar?: () => void;
  /** Se ha llegado con un botón que ya no está: el foco pasa al campo. */
  enfocada?: boolean;
  /** La forma del faro que se estaba viendo. */
  faro?: MemoriaDibujo;
  /** Lo que se ve debajo mientras no hay nada escrito. */
  children?: React.ReactNode;
}) {
  const id = useId();
  const [escrito, setEscrito] = useState("");
  const [frecuencia, setFrecuencia] = useState<Frequency>("daily");
  const [guardando, setGuardando] = useState(false);
  const { previa, error, mirando, leer } = usePreviaDeFrase(escrito);
  const regla = previa?.regla as ApiRule | null | undefined;
  const prefill = regla ? prefillDeRegla(regla) : null;
  const muestra = previa?.muestra ?? [];
  const problema = error
    ? error instanceof ApiError && error.status === 422
      ? error.message
      : "No se pudo leer la frase. Vuelve a intentarlo."
    : previa && !regla && !mirando
      ? "No hemos entendido qué vigilar. Prueba con un producto, un órgano o un sitio."
      : null;

  const encender = async () => {
    setGuardando(true);
    // Enter puede llegar antes que la previa de lo último que se ha tecleado: se guarda lo escrito, no lo anterior.
    const lectura = await leer().catch(() => null);
    const leida = lectura?.regla as ApiRule | null | undefined;
    // Si deja algo fuera y aún no se había enseñado, no se guarda: se lee y se vuelve a pulsar.
    const sinAvisar = mirando && Boolean(lectura?.sin_guardar?.length);
    if (leida && !sinAvisar) {
      const nombre = nombreDeRegla(leida) ?? escrito.trim();
      await onEncender(
        ruleToBody(leida, { nombre, frequency: frecuencia, active: true }),
        lectura?.ruido_alto ? "si" : "no",
      );
    }
    setGuardando(false);
  };

  return (
    <div className="h-full overflow-y-auto">
      <div className={cn(MARCO, "relative flex-none overflow-hidden xl:min-h-[25.25rem]")}>
        <FaroDibujo
          abertura={ABERTURA_SOLO}
          memoria={faro}
          haces={[{ id: "nueva", luz: regla ? "encendido" : "apagado", puntos: muestra.map((fila) => puntoDe(fila)) }]}
        />
        <form
          className="relative px-4 pt-4 pb-6 md:px-7 xl:w-[45%]"
          onSubmit={(evento) => {
            evento.preventDefault();
            if (escrito.trim() && !guardando) void encender();
          }}
        >
          {onCancelar ? <FraseBanda primera="¿Qué vigilamos?" /> : <FraseBanda {...fraseDeVigilancia([], null)} />}
          <label htmlFor={id} className="text-tf-lede mt-2 block font-normal">
            Escríbelo con tus palabras
          </label>
          <Input
            id={id}
            ref={enfocada ? enfocar : undefined}
            autoComplete="off"
            maxLength={200}
            placeholder="p. ej. SAP en Cataluña de más de 100.000 €"
            value={escrito}
            onChange={(evento) => setEscrito(evento.target.value)}
            aria-invalid={Boolean(problema)}
            aria-describedby={`${id}-lectura`}
            className="text-campo mt-2 h-11 max-w-lg"
          />
          <div id={`${id}-lectura`} aria-live="polite" className="mt-3 min-h-6">
            {problema ? (
              <p className="text-tf-body text-warning">{problema}</p>
            ) : regla ? (
              <>
                <CriteriosDeRegla rule={regla} catalogos={catalogos} />
                {previa!.sin_guardar?.length ? (
                  <p className="text-tf-meta mt-2">De la frase no se guarda: {previa!.sin_guardar.join(", ")}.</p>
                ) : null}
              </>
            ) : (
              <div className="flex flex-wrap gap-2">
                {EJEMPLOS.map((ejemplo) => (
                  <Button key={ejemplo} type="button" variant="quiet" size="sm" onClick={() => setEscrito(ejemplo)}>
                    {ejemplo}
                  </Button>
                ))}
              </div>
            )}
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button type="submit" disabled={!escrito.trim() || guardando || Boolean(problema)}>
              Encender
            </Button>
            {onCancelar && (
              <Button type="button" variant="outline" onClick={onCancelar}>
                Cancelar
              </Button>
            )}
            <Segmented
              aria-label="Cada cuánto te avisamos"
              value={frecuencia}
              onChange={setFrecuencia}
              options={FREQ_CORTA}
              className="md:ml-2"
            />
          </div>
          {/* Con una lista («Cataluña o Valencia») el formulario perdería lo ya entendido: no se ofrece. */}
          {(!regla || prefill) && (
            <Button
              type="button"
              variant="link"
              size="sm"
              className="mt-3 h-auto px-0"
              onClick={() => onMasCriterios(prefill)}
            >
              Rellenar por campos: CPV, importe, comunidad…
            </Button>
          )}
        </form>
        {previa && regla && <Cuantas previa={previa} />}
      </div>
      <div className="px-4 pt-5 pb-8 md:px-6">
        {!regla ? (
          children || <PanelEmpty size="linea" title="Escribe y verás aquí cuántas entran." />
        ) : muestra.length === 0 ? (
          <PanelEmpty size="linea" title="Ahora no hay nada abierto. Te avisamos cuando salga." />
        ) : (
          <section aria-label="Lo que entraría hoy">
            <PanelTitle as="h2" title={`Así entraría hoy: ${formatNumber(previa!.total)}`} />
            <ul className={cn(SUPERFICIE_PANEL, "divide-divider divide-y")}>
              {muestra.slice(0, 8).map((fila) => (
                <FilaLicitacion key={fila.id_externo} licitacion={fila}>
                  <p className="text-tf-meta text-muted-foreground mt-1 truncate">{fila.organo_contratacion}</p>
                </FilaLicitacion>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

/** Al final del haz: cuántas hay abiertas y a qué ritmo salen. */
function Cuantas({ previa }: { previa: PreviewRegla }) {
  const serie = previa.serie_semanal ?? [];
  const tope = Math.max(1, ...serie.map(({ n }) => n));
  return (
    <div
      aria-live="polite"
      className="relative px-4 pb-6 md:px-7 xl:absolute xl:inset-y-0 xl:right-0 xl:left-[84.6%] xl:flex xl:flex-col xl:justify-center xl:p-0"
    >
      <p className="text-tf-body font-medium">
        <span className="font-display tf-tnum text-tf-titular block leading-none font-semibold">
          {formatNumber(previa.total)}
        </span>
        {previa.total === 1 ? "abierta ahora" : "abiertas ahora"}
      </p>
      {serie.length > 0 && (
        <svg
          viewBox={`0 0 ${serie.length * 10} 24`}
          preserveAspectRatio="xMinYMid"
          aria-hidden="true"
          className="mt-3 h-8 w-40"
        >
          {serie.map(({ semana, n }, i) => (
            <rect
              key={semana}
              x={i * 10}
              y={24 - Math.max(1, (n / tope) * 24)}
              width="7"
              height={Math.max(1, (n / tope) * 24)}
              rx="1"
              className="fill-orilla"
            />
          ))}
        </svg>
      )}
      <p className={cn("text-tf-meta mt-1", previa.ruido_alto && "text-warning")}>{ritmo(previa)}</p>
      {serie.length > 0 && (
        <p className="sr-only">
          Por semana desde el {formatDate(serie[0].semana)}: {serie.map(({ n }) => n).join(", ")}.
        </p>
      )}
    </div>
  );
}
