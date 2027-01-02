"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { UserPlus } from "lucide-react";
import { PanelError } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { claseVistaMarco, MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/hooks/use-media-query";
import type { Organization } from "@/hooks/use-organization";
import { cn, formatNumber } from "@/lib/utils";
import { usePersonas } from "../../_hooks/use-personas";
import type { RolAsignable } from "../../_lib/etiquetas";
import { ISLA_ANCHA, ISLA_ESTRECHA } from "../../_lib/isla";
import { type Elegida, fraseDeEspera } from "../../_lib/personas";
import { Ficha } from "./ficha";
import { Isla } from "./isla";
import { IslaDibujo } from "./isla-dibujo";
import { ListaPersonas } from "./lista-personas";
import { YaNoEstan } from "./ya-no-estan";

const CicloOrganizacion = dynamic(() => import("../ciclo-organizacion").then((modulo) => modulo.CicloOrganizacion), {
  loading: () => <Skeleton className="h-11 w-60 rounded-md" />,
});

export function PersonasView({
  organizacion,
  canManage,
  onCrearOtra,
}: {
  organizacion: Organization;
  canManage: boolean;
  /** Lleva al primer día de una organización nueva. */
  onCrearOtra: () => void;
}) {
  const personas = usePersonas(organizacion, canManage);
  const { miembros, pendientes, equipo, invitaciones, pulso, marcada, setModo } = personas;
  const [vista, setVista] = React.useState<"isla" | "lista">("isla");
  const ficha = React.useRef<HTMLElement>(null);
  const isla = useMediaQuery("(min-width: 48rem)") ? ISLA_ANCHA : ISLA_ESTRECHA;
  const esPersonal = organizacion.is_personal;
  const espera = esPersonal
    ? { texto: "Con un equipo, cada oferta tiene a su gente.", urgente: false }
    : fraseDeEspera(invitaciones);

  // En una pantalla estrecha la ficha queda debajo de la isla.
  const traerFicha = () => requestAnimationFrame(() => ficha.current?.scrollIntoView?.({ block: "nearest" }));
  const elegir = (nueva: Elegida) => {
    personas.elegir(nueva);
    traerFicha();
  };

  if (miembros.isError)
    return (
      <div className="p-4 md:p-6">
        <PanelError
          title="No se pudieron cargar los miembros"
          error={miembros.error}
          onRetry={() => void miembros.refetch()}
        />
      </div>
    );

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="bg-rail flex-none xl:grid xl:grid-cols-[minmax(0,1fr)_26rem]">
        <div className={cn(MARCO, "relative min-w-0 pb-4")}>
          <div className="relative z-10 space-y-4 px-4 pt-3 md:px-7 xl:absolute xl:max-w-2xl">
            {miembros.data ? (
              <FraseBanda
                primera={
                  esPersonal
                    ? "Aquí solo estás tú."
                    : `Tu equipo: ${equipo.length === 1 ? "1 persona" : `${formatNumber(equipo.length)} personas`}.`
                }
                segunda={espera?.texto}
                espera={espera?.urgente}
              />
            ) : (
              <Skeleton className="h-10 w-80 max-w-full rounded-md" />
            )}
            <div className="flex gap-2">
              {esPersonal ? (
                <Button className="h-11 max-md:flex-1" onClick={onCrearOtra}>
                  Crear un equipo
                </Button>
              ) : canManage ? (
                <Button
                  className="h-11 max-md:flex-1"
                  onClick={() => {
                    setModo({ invitar: true });
                    traerFicha();
                  }}
                >
                  <UserPlus aria-hidden="true" />
                  Invitar
                </Button>
              ) : null}
              <div role="group" aria-label="Cómo verlo" className="bg-rail-hover flex gap-0.5 rounded-xl p-0.5">
                {(["isla", "lista"] as const).map((clave) => (
                  <button
                    key={clave}
                    type="button"
                    aria-pressed={vista === clave}
                    onClick={() => setVista(clave)}
                    className={cn(claseVistaMarco(vista === clave), "md:h-10")}
                  >
                    {clave === "isla" ? "Isla" : "Lista"}
                  </button>
                ))}
              </div>
            </div>
            {pendientes.isError ? (
              <p role="alert" className="text-tf-body flex flex-wrap items-center gap-x-3">
                No se pudieron cargar las invitaciones.
                <Button variant="link" className="h-11 px-0 md:h-9" onClick={() => void pendientes.refetch()}>
                  Reintentar
                </Button>
              </p>
            ) : null}
          </div>
          {!miembros.data ? (
            <div aria-hidden="true" className="relative h-[506px] md:h-[694px] xl:mt-11">
              <IslaDibujo isla={isla} />
            </div>
          ) : vista === "lista" ? (
            <div className="px-4 pt-5 md:px-7 xl:pt-48">
              <ListaPersonas
                equipo={equipo}
                invitaciones={invitaciones}
                pulso={pulso.data}
                elegida={marcada}
                onElegir={elegir}
              />
            </div>
          ) : (
            <div className="overflow-x-clip xl:pt-11">
              <Isla
                isla={isla}
                equipo={equipo}
                invitaciones={invitaciones}
                pulso={pulso.data}
                elegida={marcada}
                onElegir={elegir}
                onVerLista={() => setVista("lista")}
                puedeMover={(alguien) => personas.rolesDe(alguien).length > 0}
                onSoltar={(alguien, altura) => {
                  traerFicha();
                  return personas.soltar(alguien, altura);
                }}
              />
              {canManage && equipo.length > 1 ? (
                // 12 px, y más con la letra del navegador agrandada: los nombres de la isla crecen y su alto no.
                <p className="text-tf-body text-rail-muted relative px-4 pt-[calc(4rem-52px)] md:px-7">
                  Arrastra a alguien a otra altura para cambiar lo que puede hacer. Al agua, para quitar.
                </p>
              ) : null}
            </div>
          )}
        </div>
        <div className="px-3 pb-4 xl:relative xl:z-10 xl:py-2 xl:pr-6 xl:pl-0">
          <Ficha ref={ficha} organizacion={organizacion} canManage={canManage} personas={personas} />
        </div>
      </div>
      {esPersonal ? null : (
        <div className="flex flex-1 flex-col gap-x-16 gap-y-8 px-4 py-6 md:flex-row md:px-7">
          <YaNoEstan
            miembros={miembros.data ?? []}
            puedeReadmitir={(alguien) => personas.rolesDe(alguien).includes(alguien.role as RolAsignable)}
            ocupada={personas.ocupada}
            onReadmitir={(alguien) => void personas.readmitir(alguien)}
          />
          <section aria-labelledby="la-organizacion" className="min-w-0 flex-1 space-y-3">
            <h2 id="la-organizacion" className="font-display text-tf-title truncate font-semibold">
              {organizacion.name}
            </h2>
            <CicloOrganizacion organizacion={organizacion} />
            <Button variant="link" className="h-11 px-0 md:h-9" onClick={onCrearOtra}>
              Crear otra organización
            </Button>
          </section>
        </div>
      )}
    </div>
  );
}
