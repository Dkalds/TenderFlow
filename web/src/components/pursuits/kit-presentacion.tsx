"use client";

/**
 * F2.3 — Kit de presentación: qué documentos exige el pliego, en qué sobre, y
 * cuáles están listos. Va en el Resumen de la ficha, debajo del contraste del
 * pliego: lo que se decide y con qué se presenta, en la misma columna.
 *
 * El responsable de cada documento es el de su **tarea** (C6.1): elegir a
 * alguien crea la tarea «Kit: …» o reasigna la que ya había. Así el reparto
 * aparece también en la agenda y en la próxima acción de la oportunidad, y no
 * en una columna del kit que nadie más lee.
 *
 * Sin documentos extraídos el kit está vacío **y lo dice**: nunca propone una
 * lista genérica (un DEUC y una declaración responsable «por defecto» se
 * darían por leídos del pliego).
 */
import * as React from "react";
import { Loader2 } from "lucide-react";
import { toast } from "@/lib/toast";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Panel, PanelEmpty, PanelError, PanelLoading, PanelTitle, ROTULO_DATO } from "@/components/console/panel";
import { KitDocumento } from "@/components/pursuits/kit-documento";
import { formatDate } from "@/components/pursuits/pursuit-presenters";
import { SugerenciaBiblioteca } from "@/components/pursuits/sugerencia-biblioteca";
import { useOrganizationMembers, usePuedeEscribir } from "@/hooks/use-organization";
import { useTenderFactSheetExtraction } from "@/hooks/use-tender-fact-sheet";
import { cn } from "@/lib/utils";
import {
  type ItemKit,
  type KitPresentacion,
  registrarKitAbierto,
  resumenKit,
  useAsignarKitItem,
  useMarcarKitItem,
  usePursuitKit,
} from "@/hooks/use-pursuit-kit";

const SOBRES: Array<{ key: ItemKit["sobre"]; titulo: string }> = [
  { key: "sobre_a", titulo: "Sobre A" },
  { key: "sobre_b", titulo: "Sobre B" },
  { key: "sobre_c", titulo: "Sobre C" },
  { key: "otro", titulo: "Otros documentos" },
];

const ESTADO_TAREA: Record<string, string> = {
  pendiente: "tarea pendiente",
  en_curso: "tarea en curso",
  hecha: "tarea hecha",
  descartada: "tarea descartada",
};

const SIN_RESPONSABLE = "sin-responsable";

export function KitPresentacionPanel({ pursuitId, organizationId }: { pursuitId: number; organizationId: number }) {
  const { data: kit, isPending, error, refetch } = usePursuitKit(pursuitId);
  const marcar = useMarcarKitItem(pursuitId);
  const asignar = useAsignarKitItem(pursuitId);
  const members = useOrganizationMembers(organizationId).data ?? [];
  const puedeEscribir = usePuedeEscribir();

  const registrado = React.useRef(false);
  React.useEffect(() => {
    if (kit && !registrado.current) {
      registrado.current = true;
      registrarKitAbierto(kit);
    }
  }, [kit]);

  if (isPending) {
    return (
      <Panel id="ficha-kit">
        <PanelLoading height={160} />
      </Panel>
    );
  }
  if (error || !kit) {
    return (
      <Panel id="ficha-kit">
        <PanelTitle title="Kit de presentación" />
        <PanelError
          variant="inline"
          title="No se pudo cargar el kit de presentación"
          error={error}
          message={error ? undefined : "No hay respuesta que enseñar. Vuelve a intentarlo."}
          onRetry={() => void refetch()}
        />
      </Panel>
    );
  }

  const { listos, total } = resumenKit(kit);

  return (
    // El panel se nombra por su título y es el destino del paso «Documentación
    // del kit lista».
    <Panel id="ficha-kit" tabIndex={-1} className="outline-none" aria-labelledby={`kit-${pursuitId}`}>
      <PanelTitle
        id={`kit-${pursuitId}`}
        title="Kit de presentación"
        hint={total ? `${listos} de ${total} documentos listos` : "Documentos que exige el pliego"}
      />
      {kit.sin_extraccion || total === 0 ? (
        <KitSinDocumentos licitacionId={kit.licitacion_id} estadoFicha={kit.estado_ficha} />
      ) : (
        <div className="space-y-4">
          {SOBRES.map((sobre) => {
            const items = (kit.items ?? []).filter((item) => item.sobre === sobre.key);
            if (items.length === 0) return null;
            return (
              <section key={sobre.key} aria-label={sobre.titulo}>
                <h4 className={cn("mb-1.5", ROTULO_DATO)}>{sobre.titulo}</h4>
                <ul className="divide-divider divide-y">
                  {items.map((item) => {
                    const checkId = `kit-${pursuitId}-${item.clave}`;
                    const selectId = `${checkId}-responsable`;
                    return (
                      <li key={item.clave} className="flex flex-col gap-2 py-2 sm:flex-row sm:items-start sm:gap-3">
                        <div className="flex min-w-0 flex-1 items-start gap-2">
                          <Checkbox
                            id={checkId}
                            className="mt-0.5"
                            checked={item.listo}
                            disabled={!puedeEscribir || marcar.isPending}
                            onCheckedChange={(value) =>
                              marcar.mutate({ clave: item.clave, listo: value === true, huella: item.huella })
                            }
                          />
                          <div className="min-w-0">
                            <label htmlFor={checkId} className="text-tf-body leading-snug font-medium">
                              {item.nombre}
                            </label>
                            {item.descripcion ? (
                              <p className="text-tf-meta text-muted-foreground leading-snug">{item.descripcion}</p>
                            ) : null}
                            <p className="text-tf-micro text-muted-foreground">
                              {item.subsanable === true ? "Subsanable · " : null}
                              {item.revisar
                                ? "Revisar: confirma el requisito actual"
                                : item.listo && item.marcado_en
                                  ? `Listo desde ${formatDate(item.marcado_en)}`
                                  : "Pendiente"}
                              {item.tarea_estado ? ` · ${ESTADO_TAREA[item.tarea_estado] ?? item.tarea_estado}` : null}
                              {item.tarea_vence ? ` · vence ${formatDate(item.tarea_vence)}` : null}
                            </p>
                            {!item.listo && (
                              <SugerenciaBiblioteca
                                pursuitId={pursuitId}
                                organizationId={organizationId}
                                pedido={item.nombre}
                              />
                            )}
                            {item.plantilla ? (
                              <KitDocumento
                                pursuitId={pursuitId}
                                licitacionId={kit.licitacion_id}
                                plantilla={item.plantilla}
                                nombre={item.nombre}
                              />
                            ) : null}
                          </div>
                        </div>
                        <div className="sm:w-52">
                          <label htmlFor={selectId} className="sr-only">
                            Responsable de {item.nombre}
                          </label>
                          <Select
                            value={item.responsable_user_id ? String(item.responsable_user_id) : SIN_RESPONSABLE}
                            disabled={!puedeEscribir || asignar.isPending}
                            onValueChange={(value) => {
                              if (value === SIN_RESPONSABLE) return;
                              asignar.mutate(
                                { clave: item.clave, responsable_user_id: Number(value) },
                                {
                                  onSuccess: () => toast.success("Responsable asignado: tarea creada"),
                                },
                              );
                            }}
                          >
                            <SelectTrigger id={selectId} className="text-tf-meta h-8">
                              <SelectValue placeholder="Sin responsable" />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value={SIN_RESPONSABLE} disabled>
                                Sin responsable
                              </SelectItem>
                              {members.map((member) => (
                                <SelectItem key={member.user_id} value={String(member.user_id)}>
                                  {member.display_name ?? member.email ?? `Usuario ${member.user_id}`}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
          <p className="text-tf-micro text-muted-foreground">
            Asignar un documento crea una tarea con su nombre. Si la tarea se borra, el documento vuelve a quedar sin
            responsable.
          </p>
        </div>
      )}
    </Panel>
  );
}

/**
 * Un kit vacío dice por qué. Sin ficha (o con la última extracción fallida) se
 * puede lanzar desde aquí, y el kit se rellena solo al terminar
 * (`useTenderFactSheetExtraction` invalida el kit). Con ficha y sin documentos
 * no hay botón: volver a extraer el mismo pliego no los hace aparecer.
 *
 * Componente aparte para que el sondeo del estado de la extracción solo exista
 * cuando el kit está vacío.
 */
function KitSinDocumentos({
  licitacionId,
  estadoFicha,
}: {
  licitacionId: string;
  estadoFicha: KitPresentacion["estado_ficha"];
}) {
  const extraction = useTenderFactSheetExtraction(licitacionId);
  const extrayendo = extraction.isStarting || extraction.running;

  if (estadoFicha === "extraida") {
    return (
      <PanelEmpty
        size="linea"
        title="La ficha del pliego no recoge documentos exigidos"
        hint="El kit no propone una lista genérica: revisa el pliego en la pestaña «Pliego» antes de dar la oferta por completa."
      />
    );
  }

  const lanzar = async () => {
    try {
      await extraction.start();
      toast.info("Extracción lanzada: el kit se rellenará al terminar");
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook.
    }
  };

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
      <PanelEmpty
        size="linea"
        className="min-w-0 flex-1 basis-72"
        title={
          extrayendo
            ? "Extrayendo la ficha del pliego…"
            : estadoFicha === "fallida"
              ? "La última extracción de la ficha falló"
              : "Aún no hay ficha del pliego"
        }
        hint={
          extrayendo
            ? "Puedes seguir trabajando: el kit aparecerá aquí al terminar."
            : estadoFicha === "fallida"
              ? "El motivo está en la pestaña «Pliego». Puedes volver a intentarlo."
              : "Los documentos del kit salen de la ficha del pliego. Extráela para ver qué pide y en qué sobre."
        }
      />
      {/* `outline`: el botón macizo de la ficha es el que mueve la fase. */}
      <Button variant="outline" size="sm" onClick={() => void lanzar()} disabled={extrayendo}>
        {extrayendo ? (
          <>
            <Loader2 className="animate-spin" aria-hidden="true" />
            Extrayendo…
          </>
        ) : estadoFicha === "fallida" ? (
          "Reintentar"
        ) : (
          "Extraer ficha"
        )}
      </Button>
    </div>
  );
}
