"use client";

/**
 * `/equipo` — con quién trabajas, con qué se presenta tu empresa y cómo decidís.
 *
 * Aquí queda el reparto en pestañas y lo que comparten: qué organización está
 * activa y si quien mira puede gestionarla. Personas, Empresa, Método y Actividad
 * las ve cualquier miembro; Conexiones, solo propietario y administradores: son
 * quienes pueden crear un webhook que manda datos del equipo fuera del producto.
 */

import * as React from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import type { Guardia } from "@/components/aviso-cambios-sin-guardar";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { SpaceShell } from "@/components/layout/space-shell";
import { Skeleton } from "@/components/ui/skeleton";
import { useHidratado } from "@/hooks/use-hidratado";
import { useActiveOrganizationId, useOrganizations } from "@/hooks/use-organization";
import { queryActual } from "@/lib/url-superficial";
import { PersonasView } from "./_components/personas/personas-view";
import { paradaDe } from "./_lib/pestanas";

// Solo Personas se ve al entrar: las demás no viajan en el First Load.
const loading = () => <VistaMarcoEsqueleto />;

const SelectorOrganizacion = dynamic(
  () => import("@/components/layout/selector-organizacion").then((modulo) => modulo.SelectorOrganizacion),
  { ssr: false, loading: () => <Skeleton className="h-9 w-full rounded-md" /> },
);
const EmpresaView = dynamic(() => import("./_components/empresa/empresa-view").then((modulo) => modulo.EmpresaView), {
  loading,
});
const MetodoView = dynamic(() => import("./_components/metodo/metodo-view").then((modulo) => modulo.MetodoView), {
  loading,
});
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
 * La abierta vive en `?tab=`, con las claves de siempre: hay enlaces a ellas por toda
 * la app y en correos ya enviados. Empresa y Método admiten además el panel en el
 * fragmento (`?tab=organizacion#capacidad`).
 */
const PESTANAS = [
  { key: "miembros", label: "Personas" },
  { key: "organizacion", label: "Empresa" },
  { key: "metodo", label: "Método" },
  { key: "actividad", label: "Actividad" },
];
const PESTANAS_GESTOR = [...PESTANAS, { key: "integraciones", label: "Conexiones" }];

/**
 * Superficial, como `reemplazarQuery`, pero con su propio fragmento: el que hubiera
 * nombra un panel de la pestaña que se deja, y al volver a ella la vista saltaría sola.
 */
function abrirPestana(clave: string, panel = ""): void {
  const query = queryActual();
  query.set("tab", clave);
  window.history.replaceState(null, "", `${window.location.pathname}?${query}${panel}`);
}

export default function EquipoPage() {
  const params = useSearchParams();
  // El servidor nunca sabe las organizaciones ni la activa, y el navegador muchas
  // veces ya las tiene al hidratar: hasta acabar, la página pinta «todavía no se
  // sabe», como el servidor (React #418).
  const hidratado = useHidratado();
  const organizations = useOrganizations();
  const idActivo = useActiveOrganizationId();
  const listado = hidratado ? organizations.data : undefined;
  const organizationId = hidratado ? idActivo : undefined;
  const organizacion = listado?.find(({ id }) => id === organizationId);
  const canManage = organizacion?.role === "owner" || organizacion?.role === "admin";
  const isPersonal = organizacion?.is_personal ?? false;
  const pestanas = canManage ? PESTANAS_GESTOR : PESTANAS;

  // Método era parte de «Organización»: sus enlaces llegan con la pestaña antigua.
  const pedida =
    hidratado && params.get("tab") === "organizacion" && paradaDe(window.location.hash.slice(1))
      ? "metodo"
      : params.get("tab");
  // Al pasar a una organización donde no se gestiona, «Conexiones» deja de existir:
  // se vuelve a la primera, que es la que `SpaceShell` marca.
  const pestana = pestanas.find(({ key }) => key === pedida)?.key ?? "miembros";

  // Lo que se ensaya en Método y no se ha guardado se pierde al dejarlo: se pregunta antes.
  const guardia: Guardia = React.useRef(null);
  const salir = (irse: () => void) => (guardia.current ? guardia.current(irse) : irse());

  return (
    <SpaceShell
      spaceKey="equipo"
      marco
      pestanas={pestanas}
      view={pestana}
      onViewChange={(clave) => (clave === pestana ? undefined : salir(() => abrirPestana(clave)))}
      actions={
        <div className="w-40 md:w-64">
          <SelectorOrganizacion alCambiar={salir} />
        </div>
      }
    >
      {organizations.isError ? (
        <div className="p-4 md:p-6">
          <PanelError
            title="No se pudo cargar tu organización"
            message="Sin ella no podemos enseñarte quién está en tu equipo. Recarga la página para intentarlo otra vez."
          />
        </div>
      ) : !organizacion ? (
        listado?.length ? (
          <PanelEmpty title="Elige una organización" hint="El selector de arriba tiene las tuyas." />
        ) : (
          <VistaMarcoEsqueleto />
        )
      ) : pestana === "miembros" ? (
        <PersonasView
          key={organizacion.id}
          organizacion={organizacion}
          canManage={canManage}
          onCrearOtra={() => abrirPestana("organizacion", "#nueva-organizacion")}
        />
      ) : pestana === "organizacion" ? (
        <EmpresaView key={organizacion.id} organizacion={organizacion} canManage={canManage} />
      ) : pestana === "metodo" ? (
        // `key`: lo que se ensaya para un equipo no puede seguir en pantalla al pasar a otro.
        <MetodoView key={organizacion.id} organizacion={organizacion} canManage={canManage} guardia={guardia} />
      ) : (
        <div className="h-full space-y-5 overflow-y-auto p-4 md:p-6">
          {pestana === "actividad" ? (
            <>
              <ActividadEquipo organizationId={organizationId} />
              {canManage && <AuditoriaOrganizacionCard organizationId={organizacion.id} />}
            </>
          ) : (
            <>
              <WebhooksEquipoView />
              {/* `key`: el secreto recién creado no puede seguir en pantalla al cambiar de organización. */}
              {!isPersonal && <ClavesOrganizacionCard key={organizacion.id} organizationId={organizacion.id} />}
            </>
          )}
        </div>
      )}
    </SpaceShell>
  );
}
