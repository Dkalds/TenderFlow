"use client";

/**
 * Pestaña «Organización» de `/equipo` (S2.1 y S2.2).
 *
 * Junta identidad fiscal y perfil de capacidad porque responden a la misma
 * pregunta —quién es esta organización y qué puede acreditar— y porque las dos
 * alimentan la misma pantalla al otro lado: el checklist de una oportunidad.
 *
 * La organización personal se queda fuera de esas dos a propósito: no concurre
 * a nada, así que declararle un NIF o un perfil de solvencia no sirve para
 * nada. La biblioteca de documentos sí la tiene (CU-45): borrar la cuenta la
 * vacía.
 *
 * Arriba van los dos ajustes que sí valen para cualquier organización, la
 * personal incluida: qué tecnologías puntúa el Radar y cuándo sale el informe
 * semanal. Estaban en Mi perfil, mezclados con los pesos de cada persona; son
 * decisiones del equipo y se guardan aparte, así que viven aquí.
 *
 * Después, los pesos de la matriz go/no-go: cómo pondera el equipo cada
 * criterio al decidir si se presenta (C6.4).
 *
 * Al final, lo que cierra el ciclo de la organización —salir, traspasarla,
 * borrarla (CU-26)—: es lo último que se busca y lo único irreversible.
 */

import { Aviso, PanelEmpty } from "@/components/console/panel";
import { type OrganizacionActiva, type Organization } from "@/hooks/use-organization";
import { BibliotecaCard } from "./biblioteca-card";
import { CicloOrganizacion } from "./ciclo-organizacion";
import { DatosLicitadorCard } from "./datos-licitador-card";
import { InformeSemanalCard } from "./informe-semanal-card";
import { OrganizacionCapacidadCard } from "./organizacion-capacidad-card";
import { OrganizacionNifsCard } from "./organizacion-nifs-card";
import { PesosGoNoGoCard } from "./pesos-go-no-go-card";
import { PlantillaTareasCard } from "./plantilla-tareas-card";
import { ProbabilidadesEtapaCard } from "./probabilidades-etapa-card";
import { TecnologiasOrganizacionCard } from "./tecnologias-organizacion-card";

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
  if (organizationId == null) {
    return (
      <PanelEmpty
        title="Ninguna organización seleccionada"
        hint="Elige una en «Miembros» para ver sus tecnologías, su identidad fiscal y su capacidad."
      />
    );
  }
  return (
    <div className="space-y-5">
      <TecnologiasOrganizacionCard organizationId={organizationId} canManage={canManage} />
      {/* Nace apagado: tiene que verse para que alguien lo encienda. */}
      <InformeSemanalCard organizationId={organizationId} canManage={canManage} />
      {isPersonal ? (
        <>
          <Aviso tone="info" role="note">
            Tu organización personal no concurre a licitaciones: la identidad fiscal, los datos para los
            documentos y el perfil de capacidad se declaran en una organización compartida.
          </Aviso>
          {/* Quien trabaja solo repite los mismos papeles: la biblioteca sí es suya. */}
          <BibliotecaCard organizationId={organizationId} />
        </>
      ) : (
        <>
          <OrganizacionNifsCard organizationId={organizationId} canManage={canManage} />
          <DatosLicitadorCard organizationId={organizationId} canManage={canManage} />
          <OrganizacionCapacidadCard organizationId={organizationId} canManage={canManage} />
          <BibliotecaCard organizationId={organizationId} />
          <PlantillaTareasCard organizationId={organizationId} />
          <ProbabilidadesEtapaCard organizationId={organizationId} canManage={canManage} />
        </>
      )}
      {/* Fuera del bloque compartido: la organización personal también abre
          oportunidades y decide go/no-go con estos pesos. */}
      <PesosGoNoGoCard organizationId={organizationId} canManage={canManage} />
      {organizacion && <CicloOrganizacion organizacion={organizacion} />}
    </div>
  );
}
