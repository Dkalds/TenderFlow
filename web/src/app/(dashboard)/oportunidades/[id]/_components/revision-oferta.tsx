"use client";

import { useState } from "react";
import { PanelError, PanelLoading } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useOrganizationMembers, usePuedeEscribir } from "@/hooks/use-organization";
import { useControlOferta } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";
import { detalleTecnico, getErrorMessage } from "@/lib/query-feedback";
import { toast } from "@/lib/toast";
import { FilaPlegable } from "./fila-plegable";
import {
  CASILLA,
  Documento,
  ETIQUETA,
  Escenario,
  HistorialRevisiones,
  ListaRevision,
  Matriz,
  SupuestoComite,
} from "./revision-documentos";

type Control = Schemas["ControlOferta"];

function estadoCorto(control: Control): string {
  if (control.revisar) return "Ha cambiado la oferta";
  if (control.vigente) {
    return control.historial[0]?.excepcion ? "Revisión confirmada con excepción" : "Revisión confirmada";
  }
  return control.pendiente_segunda ? "Pendiente de revisión por otra persona" : "Sin confirmar";
}

function Detalle({ pursuit }: { pursuit: Pursuit }) {
  const puedeEscribir = usePuedeEscribir();
  const { consulta, guardar } = useControlOferta(pursuit.id);
  const miembros = useOrganizationMembers(pursuit.organization_id).data ?? [];
  const [editando, setEditando] = useState<Control>();
  const control = editando ?? consulta.data;
  if (!control) {
    return consulta.error ? (
      <PanelError
        variant="inline"
        title="No se pudo revisar la oferta"
        error={consulta.error}
        onRetry={() => void consulta.refetch()}
      />
    ) : (
      <PanelLoading height={140} />
    );
  }
  const ultima = control.historial[0];
  const supuesto = ultima?.escenario?.supuesto;
  // «accion»: un 422 aquí dice qué falta en la revisión, no que falle un filtro.
  const errorAlGuardar = getErrorMessage(guardar.error, "accion");
  const estado = control.revisar
    ? "Ha cambiado la oferta. Revisa de nuevo la decisión, las tareas y el kit."
    : estadoCorto(control);
  return (
    <div className="text-tf-body max-w-[75ch] space-y-4">
      <p role="status" className="font-medium">
        {estado}
      </p>
      <ListaRevision titulo="Bloqueos de la revisión" items={control.bloqueos} bloquea />
      <ListaRevision titulo="Por comprobar" items={control.avisos} />
      <form
        onChange={(evento) => {
          setEditando(control);
          if (evento.target instanceof HTMLSelectElement && evento.target.name === "oferta_id") {
            const firma = evento.currentTarget.elements.namedItem("firma");
            if (firma instanceof HTMLInputElement) firma.checked = false;
          }
        }}
        key={`${control.revision}:${control.huella}`}
        onSubmit={(evento) => {
          evento.preventDefault();
          const datos = new FormData(evento.currentTarget);
          const numero = (campo: string) => (datos.get(campo) ? Number(datos.get(campo)) : null);
          const accion = (evento.nativeEvent as SubmitEvent).submitter?.getAttribute("value");
          const confirmar = accion === "confirmar" || accion === "segunda";
          const evidencias: Record<string, number> = {};
          for (const item of control.requisitos ?? []) {
            const adjunto = numero(`evidencia:${item.clave}`);
            if (adjunto) evidencias[item.clave] = adjunto;
          }
          guardar.mutate(
            {
              huella: control.huella,
              revision: control.revision,
              confirmar,
              doble: ultima?.doble || datos.has("doble"),
              segunda: accion === "segunda",
              evidencias,
              supuesto: datos.has("baja_pct")
                ? {
                    baja_pct: Number(datos.get("baja_pct")),
                    rival_pct: Number(datos.get("rival_pct")),
                    tecnica_rival: Number(datos.get("tecnica_rival")),
                    media_pct: numero("media_pct"),
                  }
                : null,
              horas: numero("horas"),
              coste_eur: numero("coste_eur"),
              coste_real_eur: numero("coste_real_eur"),
              oferta_id: numero("oferta_id"),
              justificante_id: numero("justificante_id"),
              firma: datos.has("firma"),
              excepcion: String(datos.get("excepcion") ?? "").trim() || null,
            },
            {
              onSuccess: () => {
                setEditando(undefined);
                toast.success(confirmar ? "Revisión registrada" : "Borrador guardado");
              },
            },
          );
        }}
      >
        <fieldset disabled={!puedeEscribir || guardar.isPending} className="min-w-0 space-y-4">
          <legend className="mb-2 font-semibold">Esfuerzo acumulado · sin IVA</legend>
          <div className="grid gap-4 sm:grid-cols-2">
            <label htmlFor="revision-horas" className={ETIQUETA}>
              Horas de preventa
              <Input
                id="revision-horas"
                name="horas"
                type="number"
                min="0"
                step="0.01"
                defaultValue={control.horas ?? ""}
              />
            </label>
            <label htmlFor="revision-coste" className={ETIQUETA}>
              Coste de preventa (€)
              <Input
                id="revision-coste"
                name="coste_eur"
                type="number"
                min="0"
                step="0.01"
                defaultValue={control.coste_eur ?? ""}
              />
            </label>
            {pursuit.status === "won" && (
              <label htmlFor="revision-real" className={ETIQUETA}>
                Coste real de ejecución (€)
                <Input
                  id="revision-real"
                  name="coste_real_eur"
                  type="number"
                  min="0"
                  step="0.01"
                  defaultValue={control.coste_real_eur ?? ""}
                />
              </label>
            )}
            <Documento nombre="oferta_id" titulo="Versión de la oferta" control={control} />
            {pursuit.submitted_at && (
              <Documento nombre="justificante_id" titulo="Justificante de entrega" control={control} />
            )}
          </div>
          <p className="text-muted-foreground text-tf-meta">
            Sube los archivos en Adjuntos. Deja en blanco las cifras que no conozcas.
          </p>
          <Matriz control={control} />
          <SupuestoComite key={control.revision} supuesto={supuesto} />
          {ultima?.escenario && <Escenario dato={ultima.escenario} />}
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              aria-label="Exigir dos revisores distintos"
              name="doble"
              className={CASILLA}
              disabled={ultima?.doble}
              defaultChecked={ultima?.doble}
            />
            Exigir dos revisores distintos desde esta revisión en adelante
          </label>
          <label htmlFor="revision-firma" className="flex items-center gap-2">
            <input
              type="checkbox"
              id="revision-firma"
              name="firma"
              className={CASILLA}
              aria-label="He comprobado la firma de esta versión"
            />
            He comprobado la firma de esta versión
          </label>
          <label htmlFor="revision-excepcion" className={ETIQUETA}>
            Excepción si quedan bloqueos, falta la firma o algún archivo
            <Input
              id="revision-excepcion"
              name="excepcion"
              maxLength={500}
              defaultValue={control.pendiente_segunda ? (ultima?.excepcion ?? "") : ""}
            />
          </label>
          {puedeEscribir && (
            <>
              <p className="text-muted-foreground text-tf-meta">
                Confirmar no envía la oferta. Guardar un borrador deja la revisión pendiente.
              </p>
              <div className="flex flex-wrap gap-2">
                {/* Sin botón macizo: el de la ficha es el que mueve la fase. */}
                <Button size="sm" variant="ghost" type="submit">
                  Guardar borrador
                </Button>
                <Button size="sm" variant="outline" type="submit" value="confirmar">
                  {control.pendiente_segunda ? "Reiniciar revisión" : "Confirmar revisión"}
                </Button>
                {control.pendiente_segunda && (
                  <Button type="submit" size="sm" variant="tinted" value="segunda">
                    Validar como segunda persona
                  </Button>
                )}
              </div>
            </>
          )}
        </fieldset>
        {guardar.error && (
          <>
            <PanelError
              variant="inline"
              title="No se guardó la revisión"
              message={errorAlGuardar}
              detail={detalleTecnico(guardar.error, errorAlGuardar)}
            />
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={consulta.isFetching}
              onClick={async (evento) => {
                const formulario = evento.currentTarget.form;
                const resultado = await consulta.refetch();
                if (resultado.isSuccess) {
                  formulario?.reset();
                  guardar.reset();
                  setEditando(undefined);
                }
              }}
            >
              Descartar cambios y actualizar
            </Button>
            {consulta.error && <PanelError variant="inline" title="No se pudo actualizar" error={consulta.error} />}
          </>
        )}
      </form>
      {ultima && <HistorialRevisiones control={control} miembros={miembros} />}
    </div>
  );
}

/**
 * Plegada en todas las fases: es un formulario largo que se rellena una vez. En
 * preparación y presentada la propia fila dice cómo está la revisión, que es
 * cuando importa; antes ni se pide.
 */
export function RevisionOferta({
  pursuit,
  abierta,
  onAlternar,
}: {
  pursuit: Pursuit;
  abierta: boolean;
  onAlternar: (abierta: boolean) => void;
}) {
  const enCurso = pursuit.status === "preparing" || pursuit.status === "submitted";
  // El mismo árbol en todas las fases: cambiar de fase no borra lo escrito.
  const { consulta } = useControlOferta(pursuit.id, enCurso);
  const control = enCurso ? consulta.data : undefined;
  const sinComprobar = enCurso && !control && consulta.error != null;
  const bloqueos = control?.bloqueos ?? [];
  const pendientes = control?.avisos.length ?? 0;
  return (
    <FilaPlegable
      titulo="Control de entrega y preventa"
      pista={
        control
          ? [pendientes > 0 && `${pendientes} por comprobar`, estadoCorto(control)].filter(Boolean).join(" · ")
          : "Horas, versión, firma y evidencias"
      }
      abierta={abierta}
      onAlternar={onAlternar}
      aviso={
        !abierta && (sinComprobar || bloqueos.length > 0) ? (
          <p className="text-destructive text-tf-meta px-4 pb-3 pl-10 font-medium md:pl-11">
            {sinComprobar
              ? "No se pudo comprobar la revisión. Abre la fila para reintentar."
              : `${bloqueos.length === 1 ? "Un bloqueo" : `${bloqueos.length} bloqueos`}: ${bloqueos.join(" · ")}`}
          </p>
        ) : null
      }
    >
      <Detalle key={pursuit.id} pursuit={pursuit} />
    </FilaPlegable>
  );
}
