"use client";

/**
 * Inspector en el mismo plano: el detalle del compromiso seleccionado.
 *
 * Cada clase de compromiso enseña lo suyo, porque lo que hace falta para
 * decidir es distinto: una oportunidad o una tarea piden sus dos fechas y la
 * lista de tareas; un contrato, su fin efectivo con el origen y cuándo se espera
 * su nuevo concurso; una señal, la regla que la trajo. La cabecera y los datos
 * comunes son los mismos para las cinco.
 *
 * **Lo que se hace con el compromiso va arriba**, justo bajo el título, y los
 * datos después. Estaba al revés —las acciones al final de un panel de 690 px—
 * y en un portátil «Abrir ficha» caía fuera de la pantalla. Si aun así el panel
 * no cabe, se desplaza él y no la página.
 *
 * **De una oportunidad por cerrar no se ofrece planificar.** Ya no admite
 * oferta: enseñarle el formulario de tareas y una «Próxima acción» vacía era
 * invitar a apuntar el siguiente paso de algo que no lo tiene. En su lugar va
 * lo que hace falta para cerrarla: en qué quedó la licitación y quién se la
 * llevó, si se sabe.
 *
 * Decisión escrita: el inspector no baja de `xl`. Lo accionable de cada
 * compromiso ya está en su ficha (abrir / completar / preparar renovación /
 * seguir / descartar / apuntar la próxima acción), así que en móvil no se
 * pierde ninguna decisión. Lo que sí queda fuera es la lista de tareas de la
 * oportunidad: en 375 px pide una hoja a pantalla completa, no un panel lateral
 * encogido, y eso es trabajo aparte — anotado como pendiente, no resuelto con
 * un `hidden`.
 */

import type { ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { urlHttp } from "@/lib/url-http";
import { cn, EMPTY, formatCompactCurrency, formatDate } from "@/lib/utils";
import { estadoLabel } from "@/lib/estados";
import { PanelEmpty, ROTULO_DATO, SectionTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button, buttonVariants } from "@/components/ui/button";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import type { Agenda } from "../../_hooks/use-agenda";
import { AgendaContrato } from "./agenda-contrato";
import { AgendaFechas } from "./agenda-fechas";
import { AgendaSenal } from "./agenda-senal";
import { AgendaTareas } from "./agenda-tareas";
import {
  bandaDe,
  claseChip,
  claveDe,
  esAnticipada,
  esRevisionDeContrato,
  etiquetaKind,
  FORMA_CHIP_PLAZO,
} from "./agenda-meta";
import { estadoDeFila, importeDe, plazoChip, tipoDeFecha, tituloDe } from "./agenda-texto";

/** `ancho`: el nombre de un órgano o de una empresa no cabe en media columna. */
function Dato({ label, valor, ancho }: { label: string; valor: ReactNode; ancho?: boolean }) {
  return (
    <div className={cn("min-w-0", ancho && "col-span-2")}>
      <dt className={ROTULO_DATO}>{label}</dt>
      <dd className="text-tf-body mt-0.5 leading-snug break-words">{valor}</dd>
    </div>
  );
}

function Cabecera({ item }: { item: PipelineAgendaItem }) {
  return (
    <div>
      <div className="mb-2 flex items-center gap-1.5">
        <span className={cn(FORMA_CHIP_PLAZO, claseChip(item))}>{plazoChip(item)}</span>
        <span className={ROTULO_DATO}>{etiquetaKind(item)}</span>
      </div>
      <h3 className="font-display text-tf-lede leading-snug font-semibold text-balance">{tituloDe(item)}</h3>
      {item.hito && <p className="text-tf-body mt-1">{item.titulo ?? item.licitacion_id}</p>}
      <p className="text-tf-meta text-muted-foreground mt-1.5">
        {tipoDeFecha(item)}
        {item.due_date ? ` · ${formatDate(item.due_date)}` : " · sin fecha"}
        {item.due_hora ? `, ${item.due_hora}` : ""}
      </p>
    </div>
  );
}

export function AgendaInspector({ agenda }: { agenda: Agenda }) {
  const item = agenda.active;
  const esRevision = item != null && esRevisionDeContrato(item);
  const esPursuitOTarea = item?.kind === "pursuit" || (item?.kind === "tarea" && !esRevision);
  const porCerrar = item?.kind === "pursuit" && bandaDe(item) === "plazo_pasado";
  const estado = item ? estadoDeFila(item) : null;
  const expediente = urlHttp(item?.url);
  const importe = item ? importeDe(item) : null;

  return (
    <aside
      aria-label="Detalle del compromiso"
      className={cn(SUPERFICIE_PANEL, "hidden min-w-0 self-start p-4 xl:block xl:max-h-full xl:overflow-y-auto")}
    >
      {!item ? (
        <PanelEmpty size="sm" hint="Selecciona un compromiso para ver su detalle." />
      ) : (
        <div className="space-y-5">
          <Cabecera item={item} />

          {(item.kind !== "senal" || item.url) && (
            <div className="flex flex-wrap gap-1.5">
              {item.kind !== "senal" && (
                <Button type="button" size="sm" onClick={() => agenda.abrir(item)} className="flex-1">
                  {esRevision
                    ? agenda.editable
                      ? "Registrar revisión"
                      : "Ver contrato"
                    : item.kind === "renovacion" && agenda.editable
                      ? "Anticipar oportunidad"
                      : "Abrir ficha"}
                </Button>
              )}
              {porCerrar && agenda.editable && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => agenda.pedirRetirada([item])}
                  className="text-muted-foreground hover:text-foreground"
                >
                  No nos presentamos
                </Button>
              )}
              {expediente && (
                // Enlace a la página del expediente en PLACSP, nunca al documento:
                // los enlaces directos a pliegos llevan tokens rotativos y caducan.
                <a
                  href={expediente}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={buttonVariants({
                    variant: "outline",
                    size: "sm",
                    className: "text-muted-foreground hover:text-foreground",
                  })}
                >
                  PLACSP
                  <ExternalLink aria-hidden="true" />
                  <AvisoPestanaNueva />
                </a>
              )}
            </div>
          )}

          {item.hito && (
            <div>
              {item.due_kind === "plazo_legal" ? (
                <>
                  <SectionTitle>Qué significa</SectionTitle>
                  <p className="text-tf-body">{item.hito.texto}</p>
                </>
              ) : (
                <>
                  <SectionTitle>Lo que dice el pliego</SectionTitle>
                  <blockquote className="text-tf-body">«{item.hito.texto}»</blockquote>
                </>
              )}
              <p className="text-tf-micro text-muted-foreground mt-1.5">
                {item.hito.explicacion ?? (item.hito.origen_fecha === "leida" ? "Fecha escrita en el pliego." : "")}
                {item.hito.cita ? ` Página ${item.hito.cita.page_number}.` : ""}
              </p>
              {item.hito.cita && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => agenda.verCita(item)}
                  className="text-muted-foreground hover:text-foreground mt-2.5"
                >
                  Ver en el pliego
                </Button>
              )}
            </div>
          )}

          {item.kind === "senal" && (
            <AgendaSenal
              item={item}
              editable={agenda.editable}
              onSeguir={() => void agenda.seguir(item)}
              onDescartar={() => agenda.descartar(item)}
              onPosponer={() => agenda.posponer(item)}
            />
          )}

          <dl className="border-divider grid grid-cols-2 gap-x-4 gap-y-3 border-t pt-4">
            {item.organo && <Dato ancho label="Órgano" valor={item.organo} />}
            <Dato
              // Sin la base acreditada no se sabe si lleva IVA: se dice que es el publicado.
              label={item.importe_eur == null && importe != null ? "Importe publicado" : "Importe"}
              valor={<span className="tf-tnum">{importe != null ? formatCompactCurrency(importe) : EMPTY}</span>}
            />
            {item.ccaa && <Dato label="CCAA" valor={item.ccaa} />}
            {estado && <Dato label="Estado" valor={estado} />}
            {item.responsible_name && <Dato label="Responsable" valor={item.responsible_name} />}
            {/* Lo que la ingesta sabe de la licitación, cuando ya está cerrada:
                es lo que permite decidir cómo se cierra la oportunidad. */}
            {item.kind === "pursuit" && item.expediente_cerrado && !esAnticipada(item) && (
              <Dato label="Licitación" valor={estadoLabel(item.expediente_estado) || "Cerrada"} />
            )}
            {(item.kind === "renovacion" || item.kind === "pursuit") && item.adjudicatario && (
              <Dato ancho label={esAnticipada(item) ? "Lo tiene" : "Adjudicatario"} valor={item.adjudicatario} />
            )}
            {item.kind === "renovacion" && item.riesgo_cambio != null && (
              <Dato
                label="Riesgo de cambio"
                valor={<span className="tf-tnum">{Math.round(item.riesgo_cambio * 100)}%</span>}
              />
            )}
          </dl>

          {/* `key` por fila y versión: cambiar de compromiso remonta el editor
              con el valor del servidor, sin efectos que sincronicen estado. */}
          {esPursuitOTarea && (
            <AgendaFechas
              key={`${claveDe(item)}:${item.version ?? 0}`}
              item={item}
              editable={agenda.editable}
              enfoque={agenda.focoAccion}
              soloPlazo={porCerrar}
              // En la lista entera y no en `items`, que ya viene filtrada.
              oportunidad={agenda.data?.items?.find(
                (otro) => otro.kind === "pursuit" && otro.pursuit_id === item.pursuit_id,
              )}
            />
          )}
          {esPursuitOTarea && !porCerrar && item.pursuit_id != null && <AgendaTareas pursuitId={item.pursuit_id} />}
          {item.kind === "contrato" && (
            <AgendaContrato
              item={item}
              editable={agenda.editable}
              guardandoFechaFin={agenda.guardandoFechaFin}
              onFijarFechaFin={(fecha, alGuardar) => agenda.fijarFechaFin(item, fecha, alGuardar)}
            />
          )}
        </div>
      )}
    </aside>
  );
}
