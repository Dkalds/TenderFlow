"use client";

import { useState } from "react";
import { Panel, PanelError, PanelLoading, SectionTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useOrganizationMembers, usePuedeEscribir } from "@/hooks/use-organization";
import { useControlOferta } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";
import { formatDateTime } from "@/lib/utils";
import { toast } from "@/lib/toast";
import { Escenario, SupuestoComite, Matriz, Documento } from "./revision-documentos";

type Control = Schemas["ControlOferta"];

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
  const estado = control.revisar
    ? "Ha cambiado la oferta. Revisa de nuevo la decisión, las tareas y el kit."
    : control.vigente
      ? ultima?.excepcion
        ? "Revisión confirmada con excepción"
        : "Revisión confirmada"
      : control.pendiente_segunda
        ? "Pendiente de revisión por otra persona"
        : "Sin confirmar";
  return (
    <div className="text-tf-meta mt-3 space-y-3">
      <p role="status" className="font-medium">
        {estado}
      </p>
      {control.bloqueos.length > 0 && (
        <div>
          <h4 className="text-destructive font-medium">Bloqueos de la revisión</h4>
          <ul className="list-disc pl-5">
            {control.bloqueos.map((b, i) => (
              <li key={`${i}-${b}`}>{b}</li>
            ))}
          </ul>
        </div>
      )}
      {control.avisos.length > 0 && (
        <div>
          <h4 className="font-medium">Por comprobar</h4>
          <ul className="text-muted-foreground list-disc pl-5">
            {control.avisos.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}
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
        <fieldset disabled={!puedeEscribir || guardar.isPending} className="min-w-0 space-y-3">
          <legend className="mb-1 font-medium">Esfuerzo acumulado · sin IVA</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <label htmlFor="revision-horas">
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
            <label htmlFor="revision-coste">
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
              <label htmlFor="revision-real">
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
          <p className="text-muted-foreground">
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
              aria-label="He comprobado la firma de esta versión"
            />
            He comprobado la firma de esta versión
          </label>
          <label htmlFor="revision-excepcion" className="block">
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
              <p className="text-muted-foreground">
                Confirmar no envía la oferta. Guardar un borrador deja la revisión pendiente.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="outline" type="submit">
                  Guardar borrador
                </Button>
                <Button size="sm" type="submit" value="confirmar">
                  {control.pendiente_segunda ? "Reiniciar revisión" : "Confirmar revisión"}
                </Button>
                {control.pendiente_segunda && (
                  <Button type="submit" size="sm" value="segunda">
                    Validar como segunda persona
                  </Button>
                )}
              </div>
            </>
          )}
        </fieldset>
        {guardar.error && (
          <>
            <PanelError variant="inline" title="No se guardó la revisión" error={guardar.error} />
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
      {ultima && (
        <details>
          <summary className="cursor-pointer">Historial de revisiones · últimas {control.historial.length}</summary>
          <ol className="divide-divider divide-y">
            {control.historial.map((r) => (
              <li key={r.revision} className="py-2 break-words">
                #{r.revision} · {formatDateTime(r.created_at)} ·{" "}
                {r.confirmada
                  ? r.segunda
                    ? "Segunda validación"
                    : r.doble
                      ? "Primera validación"
                      : "Confirmada"
                  : "Borrador"}
                {" · "}
                {miembros.find((m) => m.user_id === r.actor_user_id)?.display_name ?? "Sin nombre"}
                {r.firma ? " · firma comprobada" : " · firma sin verificar"}
                {r.oferta_id && ` · oferta #${r.oferta_id}`}
                {r.justificante_id && ` · justificante #${r.justificante_id}`}
                {r.excepcion && <p>Excepción: {r.excepcion}</p>}
                {Object.entries(r.evidencias ?? {}).map(([clave, adjunto]) => (
                  <p key={clave}>
                    {clave} · adjunto #{adjunto}
                  </p>
                ))}
                {r.escenario && <Escenario dato={r.escenario} />}
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

export function RevisionOferta({ pursuit }: { pursuit: Pursuit }) {
  const [abierto, setAbierto] = useState(pursuit.status === "preparing" || pursuit.status === "submitted");
  return (
    <Panel>
      <SectionTitle>
        <button type="button" aria-expanded={abierto} onClick={() => setAbierto(!abierto)} className="hover:underline">
          {abierto ? "Ocultar control de entrega y preventa" : "Revisar entrega y registrar preventa"}
        </button>
      </SectionTitle>
      {abierto && <Detalle key={pursuit.id} pursuit={pursuit} />}
    </Panel>
  );
}
