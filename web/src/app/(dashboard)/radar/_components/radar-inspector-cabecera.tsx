"use client";

import { ExternalLink, TriangleAlert, X } from "lucide-react";
import { CotaScore, esBandaConocida } from "@/components/console/chip-banda";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { AVISO_PESTANA_NUEVA } from "@/components/ui/aviso-pestana-nueva";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import type { RadarTender } from "@/hooks/use-radar";
import { estadoLabel } from "@/lib/estados";
import { fuenteLinkLabel } from "@/lib/fuentes";
import { riesgoLabel } from "@/lib/riesgos";
import { urlHttp } from "@/lib/url-http";
import { daysLeft, formatCurrency } from "@/lib/utils";

/**
 * Cabecera del inspector: la cota de la señal con su banda dicha al lado, el
 * expediente con la salida a su anuncio, el título, quién lo convoca y la línea
 * que resume por qué mirarla, que empieza por el importe. El órgano y el importe
 * van aquí y no en los datos del cuerpo: con el desglose delante quedaban bajo
 * el corte, y son lo primero que se pregunta.
 *
 * Sin score se dice «Sin puntuar»; con score y una banda que no es de las
 * cuatro no se nombra ninguna, en vez de inventarla.
 *
 * El enlace a la fuente sólo aparece si la señal trae URL, y su etiqueta la
 * escribe `fuenteLinkLabel` con el nombre de la fuente: «Ver en PLACSP» dice a
 * dónde lleva.
 *
 * Los avisos de riesgo desplazan al estado y al plazo y no se suman a ellos: si
 * el scoring marcó algo (plazo imposible, criterio subjetivo…), eso es lo que
 * hay que leer primero. Cuando no hay avisos se dice el estado y el plazo, cada
 * uno declarando su ausencia si la fuente no lo publica.
 *
 * `onClose` sólo llega en el modo Sheet (md–xl): anclado no hay nada que
 * cerrar, así que el botón no existe en vez de existir sin efecto.
 */
export function InspectorCabecera({ tender, onClose }: { tender: RadarTender; onClose?: () => void }) {
  const days = daysLeft(tender.fecha_limite);
  const nombreBanda = tender.score == null ? "Sin puntuar" : esBandaConocida(tender.band) ? tender.band : null;
  const anuncio = urlHttp(tender.url);
  const importe =
    tender.importe != null ? (
      <span className="tf-tnum text-tf-body text-foreground font-semibold">{formatCurrency(tender.importe)}</span>
    ) : (
      <span className="text-tf-body text-muted-foreground">Sin importe publicado</span>
    );

  return (
    <div className="border-divider flex-none border-b px-4.5 pt-4 pb-4">
      <div className="mb-3 flex items-center gap-3">
        <CotaScore score={tender.score} banda={tender.band} size="lg" />
        <div className="min-w-0 flex-1">
          {nombreBanda && <p className="font-display text-tf-lede">{nombreBanda}</p>}
          <p className="text-tf-micro text-muted-foreground mt-0.5 font-mono break-all">
            {tender.expediente ?? tender.id_externo}
          </p>
          {anuncio && (
            <a
              href={anuncio}
              target="_blank"
              rel="noreferrer"
              className="text-tf-meta text-primary inline-flex min-h-6 items-center gap-1 font-medium hover:underline"
            >
              {fuenteLinkLabel(tender.fuente, anuncio)}
              <span className="sr-only">{AVISO_PESTANA_NUEVA}</span>
              <ExternalLink className="h-3 w-3 flex-none" aria-hidden="true" />
            </a>
          )}
        </div>
        {onClose && (
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            onClick={onClose}
            aria-label="Cerrar inspector"
            className="self-start"
          >
            <X aria-hidden="true" />
          </Button>
        )}
      </div>
      <h2 className="font-display text-tf-lede mb-1 text-pretty">
        {/* En el Sheet, la ficha se abre en su lugar y no encima. */}
        <EnlaceFicha idExterno={tender.id_externo} onClick={onClose} className="hover:underline">
          {tender.titulo}
        </EnlaceFicha>
      </h2>
      <p className="text-tf-body text-muted-foreground mb-2 text-pretty">
        {tender.organo_contratacion ?? "Sin órgano informado"}
      </p>
      {tender.risk_flags?.length ? (
        <ul className="flex flex-wrap items-center gap-1.5">
          <li className="mr-1">{importe}</li>
          {tender.risk_flags.map((flag) => (
            <li key={flag}>
              <Badge variant="warning" size="sm">
                <TriangleAlert aria-hidden="true" />
                {riesgoLabel(flag)}
              </Badge>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-tf-body text-muted-foreground text-pretty">
          {importe}.{" "}
          {tender.estado ? (
            <>
              {/* F1.8 — la etiqueta y no el código crudo (`PUB`), con su ayuda. */}
              Estado: {estadoLabel(tender.estado)} <GlosarioHint termino={tender.estado} />.
            </>
          ) : (
            "Sin estado informado."
          )}{" "}
          {days != null
            ? days >= 0
              ? `Quedan ${days} días para el cierre.`
              : `El plazo cerró hace ${Math.abs(days)} días.`
            : "Sin fecha límite publicada."}
        </p>
      )}
    </div>
  );
}
