"use client";

/**
 * Qué hacer al perder (CU-57): qué recurso cabe contra la adjudicación, hasta
 * qué día, y el escrito para pedir el expediente antes de decidirlo.
 *
 * El recurso, la fecha y los artículos los calcula la API. Aquí solo se pone lo
 * que no sabe nadie más: el día en que lo notificaron y si se descarta recurrir.
 */

import * as React from "react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { KitDocumento } from "@/components/pursuits/kit-documento";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useUpdatePursuit, type Pursuit } from "@/hooks/use-pursuits";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import type { Schemas } from "@/lib/api-types";
import { toast } from "@/lib/toast";
import { cn, diaISO } from "@/lib/utils";

type Recurso = Schemas["RecursoAdjudicacion"];

const SUBTITULO = "text-tf-body font-semibold";
const TEXTO = "text-tf-body text-muted-foreground max-w-[70ch]";

/** Hasta cuándo, en una frase. Sin plazo calculado (Navarra) lo dice la explicación. */
function Plazo({ recurso: { vence, plazo, estimado, vencido } }: { recurso: Recurso }) {
  if (!plazo) return null;
  if (!vence) {
    return <p className="text-tf-body">Tienes {plazo} desde que te notificaron la adjudicación.</p>;
  }
  const dia = <strong className="tf-tnum font-semibold">{fechaCorta(vence)}</strong>;
  if (vencido) {
    return (
      <p className="text-tf-body">
        {estimado ? "Contando desde la adjudicación publicada, el plazo" : "El plazo para recurrir"} acabó el {dia}.
        {estimado && " Si te la notificaron después, pon la fecha."}
      </p>
    );
  }
  return estimado ? (
    <p className="text-tf-body">
      Fecha estimada: {dia}, {plazo} desde la adjudicación publicada. El plazo cuenta desde que te la notificaron: pon
      la fecha para saber el día.
    </p>
  ) : (
    <p className="text-tf-body">
      Tienes hasta el {dia}, {plazo} desde la notificación.
    </p>
  );
}

function FechaDeNotificacion({
  guardada,
  guardando,
  onGuardar,
}: {
  guardada: string;
  guardando: boolean;
  onGuardar: (fecha: string) => void;
}) {
  const id = React.useId();
  const hoy = diaISO();
  const [fecha, setFecha] = React.useState(guardada);
  const futura = fecha > hoy;
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onGuardar(fecha);
      }}
      className="space-y-2"
    >
      <Field
        label="Te la notificaron el"
        htmlFor={id}
        hint="El día en que te la enviaron o te avisaron de que estaba en la sede, aunque la abrieras después."
        error={futura ? "No puede ser una fecha futura." : undefined}
        className="max-w-sm"
      >
        <Input
          id={id}
          type="date"
          max={hoy}
          value={fecha}
          disabled={guardando}
          onChange={(event) => setFecha(event.target.value)}
          className="w-44"
        />
      </Field>
      <Button type="submit" size="sm" disabled={guardando || !fecha || futura || fecha === guardada}>
        Guardar fecha
      </Button>
    </form>
  );
}

export function RecursoAdjudicacion({ pursuit, recurso }: { pursuit: Pursuit; recurso: Recurso }) {
  const tituloId = React.useId();
  const puedeEscribir = usePuedeEscribir();
  const update = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar lo del recurso" });
  const notificada = recurso.notificada_el ?? null;

  // Sin `expected_version`: es una anotación y no toca las columnas de la oportunidad.
  const guardar = async (cambio: Schemas["RecursoCambio"], hecho: string) => {
    try {
      await update.mutateAsync({ recurso: cambio });
      toast.success(hecho);
    } catch {
      // El aviso lo da el global de mutaciones, con el título del hook.
    }
  };

  return (
    <section className={cn(SUPERFICIE_PANEL, "px-4 py-4 md:px-5")} aria-labelledby={tituloId}>
      <h2 id={tituloId} className="font-display text-tf-lede font-semibold">
        Recurrir la adjudicación
      </h2>
      {recurso.descartado ? (
        <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-2">
          <p className={TEXTO}>Habéis decidido no recurrir. El plazo ya no sale en la agenda ni se avisa de él.</p>
          {puedeEscribir && (
            <Button
              size="sm"
              variant="outline"
              disabled={update.isPending}
              onClick={() =>
                void guardar({ notificada_el: notificada, descartado: false }, "Vuelve a estar en la agenda")
              }
            >
              Volver a valorarlo
            </Button>
          )}
        </div>
      ) : (
        <>
          <div className="mt-1.5">
            <Plazo recurso={recurso} />
          </div>
          <div className="mt-4 grid items-start gap-x-8 gap-y-5 lg:grid-cols-2">
            <div className="space-y-1">
              <h3 className={SUBTITULO}>{recurso.nombre}</h3>
              <p className={TEXTO}>{recurso.explicacion}</p>
              <p className="text-tf-meta text-muted-foreground max-w-[70ch]">{recurso.base_legal}</p>
            </div>
            <div className="space-y-5">
              {/* Sin plazo que calcular (Navarra), la fecha no serviría de nada. */}
              {puedeEscribir && recurso.plazo && (
                <FechaDeNotificacion
                  // Al guardarla, o al pasar a otra oportunidad, el campo vuelve a lo guardado.
                  key={`${pursuit.id}:${notificada}`}
                  guardada={notificada ?? ""}
                  guardando={update.isPending}
                  onGuardar={(fecha) => void guardar({ notificada_el: fecha, descartado: false }, "Fecha guardada")}
                />
              )}
              <div>
                <h3 className={SUBTITULO}>Antes de decidir, pide el expediente</h3>
                <p className={cn(TEXTO, "mt-1")}>{recurso.acceso}</p>
                <KitDocumento
                  pursuitId={pursuit.id}
                  licitacionId={pursuit.licitacion_id}
                  plantilla="acceso_expediente"
                  nombre="la solicitud de acceso al expediente"
                />
              </div>
            </div>
          </div>
          <div className="border-divider mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t pt-3">
            <p className="text-tf-meta text-muted-foreground max-w-[75ch]">
              {recurso.vence && "La fecha no descuenta los festivos autonómicos ni locales. "}
              No es asesoramiento jurídico: manda lo que diga tu notificación.
            </p>
            {puedeEscribir && !recurso.vencido && (
              <Button
                size="sm"
                variant="outline"
                disabled={update.isPending}
                onClick={() =>
                  void guardar({ notificada_el: notificada, descartado: true }, "Anotado: no vais a recurrir")
                }
              >
                No vamos a recurrir
              </Button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
