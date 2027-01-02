"use client";

import * as React from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useRolActivo } from "@/hooks/use-organization";
import type { OpcionesDescarte, RadarTender } from "@/hooks/use-radar";
import { formatFechaExpediente } from "@/lib/utils";
import type { RadarConsola } from "../_hooks/use-radar-consola";

/** Lo que hace falta para descartar con motivo una señal cualquiera. */
export type Descarte = Pick<RadarConsola, "decisiones" | "dismiss" | "restaurar">;

type Decision = NonNullable<NonNullable<RadarConsola["decisiones"]>["historial"]>[number];

/** Hasta cuándo está fuera lo que se aplazó; lo descartado no tiene fecha. */
export const hastaCuando = ({ accion, hasta }: Decision) =>
  hasta ? `${accion === "posponer" ? "Pospuesta" : "Silenciada"} hasta ${formatFechaExpediente(hasta)}` : null;

/**
 * Lo que tiene fuera de la bandeja a una señal ya descartada, o `null` si no lo está. Con dos
 * decisiones cuenta la de quien mira: es la que puede deshacer siempre.
 */
export function yaDescartada(id: string, { decisiones, restaurar }: Descarte) {
  const vigentes = decisiones?.historial?.filter((d) => d.vigente && d.id_externo === id) ?? [];
  const decision = vigentes.find((d) => !d.equipo) ?? vigentes[0];
  if (!decision) return null;
  const { equipo } = decision;
  return {
    texto: hastaCuando(decision) ?? (equipo ? "Descartada para el equipo" : "Descartada"),
    boton: equipo ? "Restaurar para el equipo" : "Restaurar",
    restaurar: !equipo || decisiones?.puede_decidir_equipo ? () => restaurar(id, equipo) : null,
  };
}

type Condicion = NonNullable<OpcionesDescarte["revisar_si"]>;
export const CONDICIONES: Record<Condicion, string> = {
  plazo: "Plazo",
  presupuesto: "Presupuesto",
  solvencia: "Solvencia",
  documentos: "Documentos",
  tecnologia: "Tecnología",
  lotes: "Lotes",
  capacidad: "Capacidad de la organización",
};

/** Sin las decisiones cargadas, o con la señal ya descartada, no se ofrece. */
function sePuedeDescartar(tender: RadarTender, decisiones: Descarte["decisiones"]) {
  return decisiones != null && !decisiones.ids.includes(tender.id_externo);
}

function Formulario({ tender, descarte }: { tender: RadarTender; descarte: Descarte }) {
  const [equipo, setEquipo] = React.useState(false);
  const [motivo, setMotivo] = React.useState("");
  const [condicion, setCondicion] = React.useState<Condicion | null>(null);
  const etiquetaMotivo = equipo ? "Motivo (visible para el equipo)" : "Motivo (privado)";
  return (
    <form
      className="text-tf-meta text-muted-foreground grid gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        descarte.dismiss(tender, { equipo, motivo: motivo.trim(), revisar_si: condicion });
      }}
    >
      <label className="grid gap-1">
        {etiquetaMotivo}
        <input
          aria-label={etiquetaMotivo}
          className="border-input bg-card text-foreground text-campo md:text-tf-body rounded-md border px-2 py-1.5"
          required
          maxLength={500}
          value={motivo}
          onChange={(event) => setMotivo(event.target.value)}
        />
      </label>
      <label className="grid gap-1">
        Aviso en Radar si cambia
        <select
          aria-label="Aviso en Radar si cambia"
          className="border-input bg-card text-foreground text-campo md:text-tf-body min-w-0 rounded-md border px-2 py-1.5"
          value={condicion ?? ""}
          onChange={(event) => setCondicion((event.target.value || null) as Condicion | null)}
        >
          <option value="">Sin aviso</option>
          {Object.entries(CONDICIONES).map(([clave, texto]) => (
            <option key={clave} value={clave}>
              {texto}
            </option>
          ))}
        </select>
        {condicion && "El aviso no restaura la señal."}
      </label>
      {descarte.decisiones?.puede_decidir_equipo && (
        <label className="flex min-h-6 items-center gap-2">
          <input
            type="checkbox"
            aria-label="Descartar para todo el equipo"
            checked={equipo}
            onChange={(event) => setEquipo(event.target.checked)}
          />
          Descartar para todo el equipo
        </label>
      )}
      <Button size="sm" type="submit" disabled={!motivo.trim()} className="justify-self-start">
        {equipo ? "Descartar para el equipo" : "Descartar solo para mí"}
      </Button>
    </form>
  );
}

/**
 * La otra mitad del botón «Descartar» del inspector. Era una franja fija encima
 * de la lista que hablaba de la señal seleccionada, lejos de ella: aquí está al
 * lado del descarte simple y solo ocupa sitio cuando se pide.
 */
export function DescarteConMotivoBoton({ tender, descarte }: { tender: RadarTender; descarte: Descarte }) {
  if (!sePuedeDescartar(tender, descarte.decisiones)) return null;
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label="Descartar con motivo"
          className="tf-pressable border-border text-muted-foreground hover:border-destructive/50 hover:text-destructive -ml-px grid h-9 w-7 flex-none place-items-center rounded-r-md border"
        >
          <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" side="top" aria-label="Descartar con motivo" className="w-[300px] p-3">
        <p className="text-tf-body mb-2.5 font-semibold">Descartar con motivo</p>
        <Formulario tender={tender} descarte={descarte} />
      </PopoverContent>
    </Popover>
  );
}

/** La misma opción en móvil, donde no hay inspector: plegada en el desglose de la fila. */
export function DescarteConMotivoPlegado({ tender, descarte }: { tender: RadarTender; descarte: Descarte }) {
  const soloLee = useRolActivo() === "viewer";
  if (soloLee || !sePuedeDescartar(tender, descarte.decisiones)) return null;
  return (
    <details className="mt-2">
      <summary className="text-tf-meta text-primary cursor-pointer py-1.5 font-medium">Descartar con motivo</summary>
      <div className="pt-1 pb-1.5">
        <Formulario tender={tender} descarte={descarte} />
      </div>
    </details>
  );
}
