"use client";

import { CodigoLegible } from "@/components/codigo-legible";
import { CompetenciaEsperadaBlock } from "@/components/competencia-esperada";
import { Fact, SectionTitle } from "@/components/console/panel";
import { FichaCalendario } from "@/components/ficha/ficha-campos";
import { ScoreDesglose } from "@/components/score-desglose";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import type { RadarTender } from "@/hooks/use-radar";
import { nombreTecnologia } from "@/lib/tecnologias";
import { daysLeft, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { urgency } from "./radar-shared";
import { RadarDecision } from "./radar-decision";

/**
 * Cuerpo del inspector: los ocho datos del anuncio, el desglose del score, la
 * línea de tiempo y la competencia esperada. Es la única parte que hace scroll.
 *
 * La competencia esperada es el bloque compartido con Detalle y la oportunidad
 * (`components/competencia-esperada.tsx`): sobre el segmento del expediente, no
 * sobre el órgano entero, y con la media de ofertas que explica la barra
 * «Competencia» del desglose de aquí arriba.
 *
 * Nada de esto se calcula aquí: el desglose viene del scoring y si no lo ha
 * devuelto se dice, en vez de pintar seis barras a cero — que se leería como
 * «puntúa cero en todo». Es el mismo `ScoreDesglose` que el popover de la fila
 * y la ficha, y la línea de tiempo es el calendario de la ficha: solo pinta las
 * fechas que el anuncio trae.
 *
 * Rótulos y datos son los primitivos de la consola (`Fact`, `SectionTitle`):
 * rótulo en frase a 11 px, la mono solo para el CPV.
 */
export function InspectorCuerpo({ tender }: { tender: RadarTender }) {
  const days = daysLeft(tender.fecha_limite);
  const urg = urgency(days);

  return (
    // Región con foco propio (axe `scrollable-region-focusable`): el cuerpo es
    // solo lectura —datos, desglose, hitos—, así que sin `tabIndex` el teclado
    // no tenía forma de desplazar lo que no cabe en el inspector.
    <div
      role="region"
      aria-label="Detalle de la señal"
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- región con scroll sin controles: WCAG 2.1.1 exige que el teclado pueda desplazarla (axe scrollable-region-focusable)
      tabIndex={0}
      className="focus-visible:ring-ring relative min-h-0 flex-1 overflow-y-auto px-4.5 pt-4 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
    >
      <div className="mb-4">
        <SectionTitle as="h3">Siguiente paso</SectionTitle>
        <RadarDecision tender={tender} />
      </div>
      <div className="border-divider bg-divider mb-5 grid grid-cols-2 gap-px overflow-hidden rounded-md border">
        <Fact label="Órgano" value={tender.organo_contratacion} />
        <Fact label="Importe" value={tender.importe != null ? formatCurrency(tender.importe) : null} variant="cifra" />
        <Fact
          label="Cierre"
          value={
            days != null ? (
              <span className={urg.texto}>{days} días</span>
            ) : tender.fecha_limite ? (
              formatFechaExpediente(tender.fecha_limite)
            ) : null
          }
          variant="cifra"
        />
        <Fact label="Tecnología" value={nombreTecnologia(tender.tecnologia ?? tender.ml_tech_principal)} />
        <Fact label="CPV" value={tender.cpv} variant="codigo" />
        <Fact label="Comunidad" value={tender.ccaa} />
        {/* F1.7 — quien no vive en la Ley 9/2017 lee «Abierto» y no «1»; la
            etiqueta y la definición las sirve `/meta/filters`. */}
        <Fact
          label="Procedimiento"
          value={tender.procedimiento ? <CodigoLegible familia="procedimiento" codigo={tender.procedimiento} /> : null}
        />
        <Fact
          label="Tramitación"
          value={tender.tramitacion ? <CodigoLegible familia="tramitacion" codigo={tender.tramitacion} /> : null}
        />
      </div>

      {/* De dónde sale el número, dicho con la ayuda del glosario y no con
          «calculado en servidor»: lo que le importa a quien lee es qué mide la
          puntuación, no dónde se calcula. */}
      <SectionTitle as="h3" hint={<GlosarioHint termino="score" />}>
        Desglose de score
      </SectionTitle>
      <div className="mb-5.5">
        <ScoreDesglose desglose={tender.desglose} pesos={tender.pesos} explicacion={tender.explicacion} />
      </div>

      <SectionTitle as="h3">Línea de tiempo</SectionTitle>
      <div className="mb-5.5">
        {tender.fecha_publicacion && tender.fecha_limite ? (
          <FichaCalendario licitacion={tender} />
        ) : (
          <p className="text-tf-meta text-muted-foreground">
            {tender.fecha_publicacion
              ? `Publicada el ${formatFechaExpediente(tender.fecha_publicacion)}. El anuncio no trae fecha de cierre.`
              : "El anuncio no trae fecha de publicación."}
          </p>
        )}
      </div>

      <CompetenciaEsperadaBlock licitacionId={tender.id_externo} />
    </div>
  );
}
