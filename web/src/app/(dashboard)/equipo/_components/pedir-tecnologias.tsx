"use client";

/**
 * Qué vende la empresa, pedido donde se echa en falta: el Radar y el Resumen lo enseñan
 * mientras la puntuación no mida el encaje (`faltaPerfil`). Se guarda en el ámbito del
 * equipo, así que lo contesta quien lo administra y vale para todos. No se cierra: se va
 * al contestarlo.
 */

import * as React from "react";
import { SIN_PERFIL } from "@/components/aviso-sin-perfil";
import { Aviso, EnlaceIr, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useActiveOrganizationId,
  useOrganizacionPersonal,
  useOrganizationMembers,
  useRolActivo,
} from "@/hooks/use-organization";
import { useOrganizationSettings, useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { textoAlerta } from "../_lib/confirmar";
import { enElEquipo, nombreCorto } from "../_lib/personas";
import { CasillasTecnologia } from "./casillas-tecnologia";

const O = new Intl.ListFormat("es", { type: "disjunction" });
const SE_NOMBRAN = 3;
const administra = (rol: string | undefined) => rol === "owner" || rol === "admin";

interface Props {
  /** Al guardarse, esto desaparece con el foco dentro: quien lo monta lo recoge. */
  onGuardado: () => void;
}

export function PedirTecnologias({ onGuardado, className }: Props & { className?: string }) {
  const rol = useRolActivo();
  const organizacion = useActiveOrganizationId();
  const [abierto, setAbierto] = React.useState(false);
  // Aquí y no en el formulario: plegarlo para mirar la lista no borra lo marcado.
  const [marcadas, setMarcadas] = React.useState<string[] | null>(null);
  const id = React.useId();
  return (
    <div className={className}>
      <Aviso
        role="note"
        variant="banda"
        className={cn("px-4 md:px-3.5", administra(rol) && "md:items-center")}
        action={
          administra(rol)
            ? // Plegado: son más de veinte casillas, y abiertas dejan la lista del Radar en tres filas.
              // Sin saber la organización no hay lista que pedir ni dónde guardarla.
              organizacion != null && (
                <Button size="sm" aria-expanded={abierto} aria-controls={id} onClick={() => setAbierto(!abierto)}>
                  Elegir qué vendes
                </Button>
              )
            : rol === "member" && <EnlaceIr href="/mi-perfil">Completar mi perfil</EnlaceIr>
        }
      >
        {SIN_PERFIL}
        {rol && !administra(rol) && <QuienLoDice />}
        {/* Guardar el suyo sí puede: por eso lleva enlace. */}
        {rol === "member" && " O completa tu perfil, que cuenta solo para ti."}
      </Aviso>
      <div id={id} hidden={!abierto}>
        {abierto && <Formulario marcadas={marcadas} onMarcar={setMarcadas} onGuardado={onGuardado} />}
      </div>
    </div>
  );
}

function QuienLoDice() {
  const { data = [] } = useOrganizationMembers(useActiveOrganizationId(), { errorEnLinea: true });
  const nombres = enElEquipo(data)
    .filter(({ role }) => administra(role))
    .slice(0, SE_NOMBRAN)
    .map(nombreCorto);
  return ` Pide a quien administra tu equipo${nombres.length ? ` (${O.format(nombres)})` : ""} que lo elija en Equipo.`;
}

interface FormularioProps extends Props {
  /** `null` si aún no se ha tocado ninguna. */
  marcadas: string[] | null;
  onMarcar: (marcadas: string[]) => void;
}

function Formulario({ marcadas, onMarcar, onGuardado }: FormularioProps) {
  const organizacion = useActiveOrganizationId();
  const personal = useOrganizacionPersonal();
  const { data, error, refetch } = useOrganizationSettings(organizacion);
  const guardar = useUpdateOrganizationSettings(organizacion);
  const familias = data?.tecnologias_disponibles ?? [];
  // Nada se propone. Si ya había alguna guardada (no siempre consta al puntuar), se ve: guardar las sustituye.
  const elegidas = marcadas ?? data?.tecnologias ?? [];
  const alerta = textoAlerta(elegidas.length);

  const enviar = async (evento: React.FormEvent) => {
    evento.preventDefault();
    try {
      await guardar.mutateAsync({ tecnologias: familias.filter((una) => elegidas.includes(una)) });
    } catch {
      return; // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook.
    }
    toast.success("Guardado. El Radar ya mira lo que vendes.");
    onGuardado();
  };

  return (
    <form
      onSubmit={(evento) => void enviar(evento)}
      className="border-divider animate-in fade-in-0 space-y-3 border-b px-4 py-3 md:px-3.5"
    >
      {error ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar la lista de tecnologías"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : data ? (
        <>
          <fieldset className="min-w-0" disabled={guardar.isPending}>
            <legend className="text-tf-body font-semibold">Qué vendes</legend>
            <CasillasTecnologia
              familias={familias.map((tecnologia) => ({ tecnologia }))}
              elegidas={elegidas}
              onElegir={onMarcar}
              className="grid-cols-2 sm:grid-cols-[repeat(auto-fill,minmax(12rem,1fr))]"
            />
          </fieldset>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <Button type="submit" disabled={!elegidas.length || guardar.isPending}>
              {guardar.isPending ? "Guardando…" : "Guardar"}
            </Button>
            <p className="text-tf-meta text-muted-foreground min-w-0">
              El Radar se queda con lo que marques{personal ? "" : ", para todo el equipo"}.
              {alerta && ` ${alerta} Salvo que ya hubiera alertas.`}
            </p>
          </div>
        </>
      ) : (
        <Skeleton className="h-40 w-full rounded-md" />
      )}
    </form>
  );
}
