"use client";

/**
 * `/equipo` — quién trabaja en la organización y qué puede acreditar.
 *
 * La página era un fichero de 494 líneas y el último inquilino de la allowlist
 * de `max-lines`: sus cinco bloques viven ahora en `_components/` y sus
 * etiquetas en `_lib/etiquetas.ts`. Lo que queda aquí es el reparto en dos
 * pestañas y el estado que las dos comparten —qué organización está activa y si
 * quien mira puede gestionarla—, que es justo lo que no se puede bajar a un
 * trozo sin duplicarlo.
 *
 * La pestaña «Organización» es el destino que S2.1 y S2.2 le habían dado a sus
 * tarjetas de NIF y capacidad: existían y estaban probadas, pero ninguna
 * pantalla las montaba. Al final lleva salir, traspasar y borrar (CU-26).
 *
 * La pestaña «Integraciones» es la mitad de S4.2 que faltaba: los webhooks de
 * la organización salieron de `/ops` (donde queda la vista global de la
 * instancia) y la vista de equipo, `WebhooksEquipoView`, no la montaba nadie.
 * Sólo la ven el propietario y los administradores: son quienes pueden crear
 * un webhook que manda datos del equipo fuera del producto, y enseñarle a un
 * miembro un formulario que el backend le va a rechazar es prometer un permiso
 * que no tiene. Debajo van las claves de API del equipo (CU-41); una organización
 * personal no las tiene, porque ahí la clave personal ya es suya.
 *
 * La pestaña «Actividad» (F4.5) es para **todos** los roles: el feed vivía
 * sólo en Dirección, que es de propietarios y administradores, y un miembro no
 * tenía dónde ver qué hizo el equipo. El backend ya lo acota por rol (sin eventos de
 * administración para un `member`), así que aquí no se filtra nada. Debajo,
 * solo para propietario y administrador, el rastro de auditoría de la
 * organización (CU-32): la API se lo niega a los demás.
 */

import * as React from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { Panel } from "@/components/console/panel";
import { SpaceShell } from "@/components/layout/space-shell";
import { Skeleton } from "@/components/ui/skeleton";
import { useHidratado } from "@/hooks/use-hidratado";
import { useActiveOrganizationId, useOrganizations, useOrganizationStore } from "@/hooks/use-organization";
import { queryActual } from "@/lib/url-superficial";
import { cn } from "@/lib/utils";
import { CrearOrganizacion } from "./_components/crear-organizacion";
import { InvitacionesPendientes } from "./_components/invitaciones-pendientes";
import { MatrizPermisos } from "./_components/matriz-permisos";
import { MiembrosCard } from "./_components/miembros-card";

// Solo «Miembros» se ve al entrar. Las otras tres pestañas viajaban igualmente
// en el First Load de /equipo, y dos de ellas (actividad, webhooks) arrastran
// pantallas completas de otros espacios.
const loading = () => <Skeleton className="h-[320px] w-full rounded-xl" />;

const OrganizacionTab = dynamic(
  () => import("./_components/organizacion-tab").then((modulo) => modulo.OrganizacionTab),
  { loading },
);
const WebhooksEquipoView = dynamic(
  () => import("../ops/_components/webhooks-view").then((modulo) => modulo.WebhooksEquipoView),
  { loading },
);
const ClavesOrganizacionCard = dynamic(
  () => import("./_components/claves-organizacion-card").then((modulo) => modulo.ClavesOrganizacionCard),
  { loading },
);
const AuditoriaOrganizacionCard = dynamic(
  () => import("./_components/auditoria-organizacion-card").then((modulo) => modulo.AuditoriaOrganizacionCard),
  { loading },
);
const ActividadEquipo = dynamic(
  () => import("../direccion/_components/actividad-equipo").then((modulo) => modulo.ActividadEquipo),
  { loading },
);

/**
 * Las pestañas de cualquier miembro. La abierta vive en `?tab=`, así que se
 * recarga y se comparte; «Organización» admite además el panel en el fragmento
 * (`?tab=organizacion#capacidad`).
 */
const PESTANAS = [
  { key: "miembros", label: "Miembros" },
  { key: "organizacion", label: "Organización" },
  { key: "actividad", label: "Actividad" },
];
/** Con «Integraciones», que solo existe para owner y admin. */
const PESTANAS_GESTOR = [...PESTANAS, { key: "integraciones", label: "Integraciones" }];

/**
 * Superficial, como `reemplazarQuery`, pero suelta el fragmento: nombra un panel
 * de la pestaña que se deja, y al volver a ella la vista saltaría sola.
 */
function abrirPestana(clave: string): void {
  const query = queryActual();
  query.set("tab", clave);
  window.history.replaceState(null, "", `${window.location.pathname}?${query}`);
}

export default function EquipoPage() {
  const pedida = useSearchParams().get("tab");
  // El servidor nunca sabe las organizaciones ni la activa (regla 2 de
  // «Prefetch en servidor» en web/AGENTS.md), y el navegador muchas veces ya
  // las tiene al hidratar: el marco pide `/organizations` antes de que se
  // revele esta página. `isPending` no lo distingue —con la respuesta en caché
  // ya no está pendiente—, así que hasta acabar la hidratación la página pinta
  // «todavía no se sabe», como el servidor. Sin esto, la pestaña
  // «Integraciones» solo existía en el cliente: React #418 en cada carga, el
  // HTML del servidor tirado y la pantalla pintada dos veces.
  const hidratado = useHidratado();
  const organizations = useOrganizations();
  const idActivo = useActiveOrganizationId();
  const listado = hidratado ? organizations.data : undefined;
  const activeOrganizationId = hidratado ? idActivo : undefined;
  const setActiveOrganizationId = useOrganizationStore((state) => state.setActiveOrganizationId);
  const activeOrganization = listado?.find((organization) => organization.id === activeOrganizationId);
  const canManage = activeOrganization ? ["owner", "admin"].includes(activeOrganization.role) : false;
  const isPersonal = activeOrganization?.is_personal ?? false;
  const pestanas = canManage ? PESTANAS_GESTOR : PESTANAS;
  // Al pasar a una organización donde no se gestiona, «Integraciones» deja de
  // existir: se vuelve a la primera, que es la que `SpaceShell` marca.
  const pestana = pestanas.find(({ key }) => key === pedida)?.key ?? "miembros";

  // Con `key`: el alta sube al principio si solo hay organización personal, y al
  // reordenarla React la mueve sin perder lo que ya se hubiera escrito.
  const alta = (
    <Panel key="alta" tono={isPersonal ? "accent" : undefined}>
      <h2 className={cn("font-display font-semibold", isPersonal ? "text-tf-title" : "text-tf-lede")}>
        {isPersonal ? "Crea una organización para trabajar en equipo" : "Crear otra organización"}
      </h2>
      <p className="text-tf-body text-muted-foreground mt-1 mb-4 max-w-[62ch]">
        Quien invites verá las mismas oportunidades, y cada persona tendrá su rol.
      </p>
      <CrearOrganizacion />
    </Panel>
  );
  const miembros = (
    <React.Fragment key="miembros">
      <MiembrosCard
        organizations={listado ?? []}
        estadoOrganizaciones={organizations.isError ? "error" : listado ? "listo" : "cargando"}
        activeOrganization={activeOrganization}
        activeOrganizationId={activeOrganizationId}
        onSelectOrganization={setActiveOrganizationId}
        canManage={canManage}
      />
      {!isPersonal && activeOrganizationId != null && (
        <InvitacionesPendientes organizationId={activeOrganizationId} canManage={canManage} />
      )}
    </React.Fragment>
  );

  return (
    <SpaceShell spaceKey="equipo" pestanas={pestanas} view={pestana} onViewChange={abrirPestana}>
      {pestana === "miembros" && (
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
          <div className="space-y-5">{isPersonal ? [alta, miembros] : [miembros, alta]}</div>
          <MatrizPermisos />
        </div>
      )}

      {pestana === "organizacion" && (
        <OrganizacionTab
          organizationId={activeOrganizationId}
          canManage={canManage}
          isPersonal={isPersonal}
          organizacion={activeOrganization}
        />
      )}

      {pestana === "actividad" && (
        <div className="space-y-5">
          <ActividadEquipo organizationId={activeOrganizationId} />
          {canManage && activeOrganizationId != null && (
            <AuditoriaOrganizacionCard organizationId={activeOrganizationId} />
          )}
        </div>
      )}

      {pestana === "integraciones" && (
        <div className="space-y-4">
          <WebhooksEquipoView />
          {/* `key`: el secreto recién creado no puede seguir en pantalla al
              cambiar de organización. */}
          {!isPersonal && activeOrganizationId != null && (
            <ClavesOrganizacionCard key={activeOrganizationId} organizationId={activeOrganizationId} />
          )}
        </div>
      )}
    </SpaceShell>
  );
}
