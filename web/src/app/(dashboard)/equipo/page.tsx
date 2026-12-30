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

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { SpaceShell } from "@/components/layout/space-shell";
import { Skeleton } from "@/components/ui/skeleton";
import { useHidratado } from "@/hooks/use-hidratado";
import { useActiveOrganizationId, useOrganizations, useOrganizationStore } from "@/hooks/use-organization";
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
 * Pestañas a las que se puede llegar con `?tab=`. El aviso de caducidad de un
 * documento (la campana) abre «Organización», donde está el perfil de
 * capacidad; «Integraciones» no entra porque solo existe para owner y admin.
 */
const PESTANAS_ENLAZABLES = new Set(["miembros", "organizacion", "actividad"]);

export default function EquipoPage() {
  const pestanaPedida = useSearchParams().get("tab");
  const pestanaInicial = pestanaPedida && PESTANAS_ENLAZABLES.has(pestanaPedida) ? pestanaPedida : "miembros";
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

  return (
    <SpaceShell spaceKey="equipo">
      <div className="space-y-5">
        <Tabs defaultValue={pestanaInicial}>
          <TabsList>
            <TabsTrigger value="miembros">Miembros</TabsTrigger>
            <TabsTrigger value="organizacion">Organización</TabsTrigger>
            <TabsTrigger value="actividad">Actividad</TabsTrigger>
            {canManage && <TabsTrigger value="integraciones">Integraciones</TabsTrigger>}
          </TabsList>

          <TabsContent value="miembros" className="space-y-5">
            <MiembrosCard
              organizations={listado ?? []}
              activeOrganization={activeOrganization}
              activeOrganizationId={activeOrganizationId}
              onSelectOrganization={setActiveOrganizationId}
              canManage={canManage}
            />

            {!isPersonal && activeOrganizationId != null && (
              <InvitacionesPendientes organizationId={activeOrganizationId} canManage={canManage} />
            )}

            <MatrizPermisos />

            {/* Al final: se crea una vez. A quien solo tiene la personal lo
                trae hasta aquí el aviso de `MiembrosCard`. */}
            <div id="crear-organizacion">
              <Panel>
                <PanelTitle title="Crear otra organización" hint="para trabajar en equipo con otras personas" />
                <CrearOrganizacion />
              </Panel>
            </div>
          </TabsContent>

          <TabsContent value="organizacion">
            <OrganizacionTab
              organizationId={activeOrganizationId}
              canManage={canManage}
              isPersonal={isPersonal}
              organizacion={activeOrganization}
            />
          </TabsContent>

          <TabsContent value="actividad" className="space-y-5">
            <ActividadEquipo organizationId={activeOrganizationId} />
            {canManage && activeOrganizationId != null && (
              <AuditoriaOrganizacionCard organizationId={activeOrganizationId} />
            )}
          </TabsContent>

          {canManage && (
            <TabsContent value="integraciones" className="space-y-4">
              <WebhooksEquipoView />
              {/* `key`: el secreto recién creado no puede seguir en pantalla al
                  cambiar de organización. */}
              {!isPersonal && activeOrganizationId != null && (
                <ClavesOrganizacionCard key={activeOrganizationId} organizationId={activeOrganizationId} />
              )}
            </TabsContent>
          )}
        </Tabs>
      </div>
    </SpaceShell>
  );
}
