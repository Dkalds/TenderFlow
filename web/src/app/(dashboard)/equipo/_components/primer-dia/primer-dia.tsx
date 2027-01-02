"use client";

/**
 * El primer día: con el NIF aparecen el nombre de la empresa y lo que ha ganado, y con
 * eso se crea el equipo ya con su ámbito y sus contratos. Lo ve quien solo tiene su
 * espacio personal y quien crea otra organización.
 */

import * as React from "react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import type { Organization } from "@/hooks/use-organization";
import { useSession } from "@/lib/auth";
import { llevarA } from "@/lib/llevar-a";
import { cn } from "@/lib/utils";
import { type EnMarcha, type Paso, type PrimerDiaEnCurso, usePrimerDia } from "../../_hooks/use-primer-dia";
import { titularDeAlcance } from "../../_lib/alcance";
import { reconocidaPor } from "../../_lib/confirmar";
import { contarInvitadas } from "../../_lib/correos";
import { ponerAncla } from "../../_lib/ancla";
import { ANCLA_NUEVA, anclaDe } from "../../_lib/editores";
import { nombreCorto } from "../../_lib/personas";
import { comoQueda, loGanado } from "../../_lib/primer-dia";
import { ENLACE } from "../personas/ficha-persona";
import { Calle } from "./calle";
import { PasoEmpresa } from "./paso-empresa";
import { PasoEquipo, PasoHecho, PasoNif, SinGuardar } from "./pasos";

const TITULO = "primer-dia-titulo";
const VA_POR: Record<Paso, number> = { nif: 0, empresa: 1, nombre: 1, equipo: 2, hecho: 3 };
const NINGUNA: ReadonlySet<string> = new Set();

export function PrimerDia({
  organizacion,
  onMarcha,
  onSalir,
  onPersonas,
}: {
  organizacion: Organization;
  /** Crearla cambia la organización activa, y esto tiene que seguir en pantalla. */
  onMarcha: (nueva: EnMarcha) => void;
  onSalir: () => void;
  onPersonas: () => void;
}) {
  const dia = usePrimerDia(organizacion, onMarcha);
  const { user } = useSession();
  const { paso, creada } = dia;

  // El botón que se pulsó ya no está: el foco pasa al paso nuevo, que se anuncia con su titular.
  const anterior = React.useRef(paso);
  React.useEffect(() => {
    if (anterior.current === paso) return;
    anterior.current = paso;
    llevarA(ANCLA_NUEVA);
  }, [paso]);

  return (
    <div
      id={ANCLA_NUEVA}
      role="group"
      aria-labelledby={TITULO}
      tabIndex={-1}
      className={cn(
        "bg-rail flex flex-col outline-none xl:grid xl:grid-cols-[minmax(0,1fr)_26rem] xl:grid-rows-[auto_1fr]",
        !organizacion.is_personal && "flex-1",
      )}
    >
      <div className={cn(MARCO, "space-y-3 px-4 pt-3 md:px-7")}>
        <div id={TITULO}>
          <FraseBanda {...titularDe(dia)} />
        </div>
        {!organizacion.is_personal && creada === null ? (
          <button
            type="button"
            className={cn(ENLACE, "diana-tactil cursor-pointer")}
            disabled={dia.ocupada}
            onClick={onSalir}
          >
            Volver a {organizacion.name}
          </button>
        ) : null}
      </div>
      <div className="z-10 px-3 pt-4 pb-4 xl:col-start-2 xl:row-span-2 xl:row-start-1 xl:pt-3 xl:pr-6 xl:pl-0">
        <div className={cn(SUPERFICIE_PANEL, "space-y-4 p-5.5")}>
          <Avance hechos={VA_POR[paso]} />
          {dia.faltaTraer ? <SinGuardar dia={dia} /> : null}
          {paso === "nif" ? (
            <PasoNif dia={dia} />
          ) : paso === "empresa" || paso === "nombre" ? (
            <PasoEmpresa key={dia.nif} dia={dia} />
          ) : paso === "equipo" && creada !== null ? (
            <PasoEquipo dia={dia} organizationId={creada} />
          ) : (
            <PasoHecho
              resultado={dia.invitadas ? contarInvitadas(dia.invitadas) : ""}
              faltaTraer={dia.faltaTraer}
              vende={dia.vende}
              onTecnologias={() => {
                onSalir();
                ponerAncla(anclaDe("ambito"));
              }}
              onEmpresa={onSalir}
              onPersonas={onPersonas}
            />
          )}
        </div>
      </div>
      <div className={cn(MARCO, "relative flex min-w-0 flex-col justify-end xl:col-start-1 xl:row-start-2")}>
        {/* El suelo, de lado a lado: también por debajo de la ficha de la derecha. */}
        <div
          aria-hidden="true"
          className="bg-cumbre-meses absolute bottom-0 left-0 h-14 w-full xl:w-[calc(100%+26rem)]"
        />
        <div className="relative overflow-x-auto px-4 pt-6 md:px-7">
          <Calle dia={dia} yo={user ? nombreCorto(user) : "Tú"} />
        </div>
      </div>
    </div>
  );
}

function titularDe(dia: PrimerDiaEnCurso): React.ComponentProps<typeof FraseBanda> {
  const { paso, propuesta, invitadas, alcance, nif } = dia;
  if (paso === "nif")
    return { primera: "¿Cuál es el NIF de tu empresa?", segunda: "Con eso montamos casi todo.", espera: true };
  if (paso === "empresa" && propuesta)
    return {
      primera: "¿Es esta tu empresa?",
      segunda:
        reconocidaPor(nif, propuesta) === "ccn"
          ? "Está en el registro del CCN."
          : loGanado(propuesta.contratos, propuesta.importe_adjudicado),
      espera: true,
    };
  if (paso === "nombre")
    return {
      primera: "¿Cómo se llama tu empresa?",
      segunda: !nif
        ? "El NIF lo puedes añadir luego."
        : dia.sinBuscar
          ? "No se pudo buscar tu NIF."
          : "Con ese NIF no vemos contratos ganados.",
      espera: true,
    };
  if (paso === "equipo")
    return {
      primera: alcance.data?.total ? titularDeAlcance(alcance.data, NINGUNA).primera : "Tu equipo está creado.",
      segunda: "¿Con quién trabajas?",
      espera: true,
    };
  return { primera: "Tu equipo ya está en marcha.", segunda: invitadas ? comoQueda(invitadas) : undefined };
}

function Avance({ hechos }: { hechos: number }) {
  return (
    <div className="space-y-2">
      <div aria-hidden="true" className="flex gap-1.5">
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            className={cn(
              "h-1.5 flex-1 rounded-full transition-colors duration-200",
              i < hechos ? "bg-estrato-3 dark:bg-primary-ramp-3" : i === hechos ? "bg-sol" : "bg-muted",
            )}
          />
        ))}
      </div>
      <p className="text-tf-body text-muted-foreground">{hechos < 3 ? `Paso ${hechos + 1} de 3` : "Hecho"}</p>
    </div>
  );
}
