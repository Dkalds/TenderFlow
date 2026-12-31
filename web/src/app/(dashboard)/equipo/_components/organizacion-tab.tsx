"use client";

/**
 * Pestaña «Organización» de `/equipo` (S2.1 y S2.2), en cuatro secciones:
 *
 * - **Con qué te presentas**: identidad fiscal, datos de la oferta, capacidad y
 *   biblioteca. Van juntas porque alimentan lo mismo al otro lado: el checklist
 *   y los documentos de una oportunidad. Mientras no hay ninguna oportunidad,
 *   también la búsqueda de licitaciones por empresa o por criterios (CU-34).
 * - **Qué puntúas**: las tecnologías que cuentan en el Radar.
 * - **Cómo trabajas**: tareas, probabilidades, los pesos de la matriz go/no-go
 *   (C6.4) y el informe semanal.
 * - **Propiedad**: salir, traspasar y borrar (CU-26). Al final porque es lo
 *   último que se busca y lo único irreversible.
 *
 * La organización personal no declara NIF ni capacidad a propósito: no concurre
 * a nada. En su sitio va el alta de una compartida, que al crearse lleva a su
 * NIF. La biblioteca sí la tiene (CU-45): borrar la cuenta la vacía. Y
 * también elige tecnologías, pesos e informe, que valen para quien trabaja solo.
 *
 * Cada panel tiene su `id` y el resto de la consola enlaza al que toca.
 */

import * as React from "react";
import dynamic from "next/dynamic";
import { PanelEmpty } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { type OrganizacionActiva, type Organization } from "@/hooks/use-organization";
import { usePursuits } from "@/hooks/use-pursuits";
import { useSaltoAlPanel } from "../_hooks/use-salto-al-panel";
import { BibliotecaCard } from "./biblioteca-card";
import { CicloOrganizacion } from "./ciclo-organizacion";
import { CrearOrganizacion } from "./crear-organizacion";
import { DatosLicitadorCard } from "./datos-licitador-card";
import { InformeSemanalCard } from "./informe-semanal-card";
import { OrganizacionCapacidadCard } from "./organizacion-capacidad-card";
import { OrganizacionNifsCard } from "./organizacion-nifs-card";
import { PanelAnclado } from "./panel-anclado";
import { PesosGoNoGoCard } from "./pesos-go-no-go-card";
import { PlantillaTareasCard } from "./plantilla-tareas-card";
import { ProbabilidadesEtapaCard } from "./probabilidades-etapa-card";
import { TecnologiasOrganizacionCard } from "./tecnologias-organizacion-card";

// Aparte: solo lo ve quien aún no tiene oportunidades. El hueco, con el alto del formulario.
const Descubrir = dynamic(() => import("./descubrir"), {
  loading: () => <Skeleton className="h-15 w-full" />,
});

function Seccion({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  const id = React.useId();
  return (
    <section aria-labelledby={id} className="space-y-4">
      <h2 id={id} className="font-display text-tf-title font-semibold">
        {titulo}
      </h2>
      {children}
    </section>
  );
}

export function OrganizacionTab({
  organizationId,
  canManage,
  isPersonal,
  organizacion,
}: {
  organizationId: OrganizacionActiva;
  canManage: boolean;
  isPersonal: boolean;
  /** La activa con su nombre y tu rol; sin ella no se ofrece salir ni borrar. */
  organizacion?: Organization;
}) {
  const contenido = React.useRef<HTMLDivElement>(null);
  useSaltoAlPanel(contenido, organizationId);
  const sinOportunidades = usePursuits().data?.total === 0;
  // El panel no espera a su contenido: el primer paso del Resumen salta a él.
  const descubrir = sinOportunidades && (
    <PanelAnclado id="encuentra-licitaciones" title="Encuentra licitaciones para tu empresa">
      <Descubrir canManage={canManage} />
    </PanelAnclado>
  );

  if (organizationId == null) {
    return (
      <PanelEmpty
        title="Ninguna organización seleccionada"
        hint="Elige una en «Miembros» para ver sus tecnologías, su identidad fiscal y su capacidad."
      />
    );
  }
  return (
    // Con `key`: lo buscado o a medio editar en una organización no se guarda en otra al cambiar.
    <div key={organizationId} ref={contenido} className="space-y-8">
      <Seccion titulo="Con qué te presentas">
        {isPersonal ? (
          <>
            <PanelAnclado id="nueva-organizacion" title="Crea tu organización" tono="accent">
              <p className="text-tf-body text-muted-foreground mb-4 max-w-[62ch]">
                Tu organización personal no concurre a licitaciones: la identidad fiscal, los datos para los documentos
                y el perfil de capacidad se declaran en una organización compartida.
              </p>
              <CrearOrganizacion />
            </PanelAnclado>
            {descubrir}
          </>
        ) : (
          <>
            {/* Encima de los que rellena: importar una empresa declara su NIF y sus referencias. */}
            {descubrir}
            <OrganizacionNifsCard organizationId={organizationId} canManage={canManage} />
            <DatosLicitadorCard organizationId={organizationId} canManage={canManage} />
            <OrganizacionCapacidadCard organizationId={organizationId} canManage={canManage} />
          </>
        )}
        {/* También en la personal: quien trabaja solo repite los mismos papeles. */}
        <BibliotecaCard organizationId={organizationId} />
      </Seccion>

      <Seccion titulo="Qué puntúas">
        <TecnologiasOrganizacionCard organizationId={organizationId} canManage={canManage} />
      </Seccion>

      <Seccion titulo="Cómo trabajas">
        {!isPersonal && (
          <>
            <PlantillaTareasCard organizationId={organizationId} />
            <ProbabilidadesEtapaCard organizationId={organizationId} canManage={canManage} />
          </>
        )}
        {/* También en la personal: abre oportunidades y decide con estos pesos. */}
        <PesosGoNoGoCard organizationId={organizationId} canManage={canManage} />
        {/* Nace apagado: tiene que verse para que alguien lo encienda. */}
        <InformeSemanalCard organizationId={organizationId} canManage={canManage} />
      </Seccion>

      {organizacion && !organizacion.is_personal && (
        // Quien no es propietario aquí solo puede salir.
        <Seccion
          titulo={organizacion.role === "owner" ? "Propiedad de la organización" : "Tu sitio en la organización"}
        >
          <CicloOrganizacion organizacion={organizacion} />
        </Seccion>
      )}
    </div>
  );
}
