"use client";

/**
 * Cola de solicitudes de acceso llegadas desde la landing.
 *
 * Antes de que existiera esta cola, el CTA público acababa en un `mailto:` y la
 * petición vivía en el buzón de alguien. Aquí se ve qué ha entrado y se marca
 * como atendida o descartada.
 *
 * La acción principal persiste una concesión dinámica antes de notificar. La
 * configuración estática sigue siendo bootstrap, pero las altas normales ya
 * no exigen editar Render ni redesplegar.
 *
 * Debajo de la cola, los otros dos caminos por los que alguien entra: los
 * invitados de un equipo a los que les falta el acceso y dárselo a quien no lo
 * ha pedido.
 *
 * Los datos y las mutaciones están en `_hooks/use-solicitudes-acceso.ts`, con la
 * explicación de por qué son dos consultas y no una lista filtrada en cliente.
 * Aquí queda la composición: el conmutador de vista, los estados de
 * carga/vacío/error y las listas.
 */

import { useState } from "react";
import { Panel, PanelEmpty, PanelError, PanelTitle, Segmented } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { useDarAcceso, useSolicitudesAcceso } from "../_hooks/use-solicitudes-acceso";
import type { OpcionesSolicitudesAcceso } from "../_hooks/use-solicitudes-acceso";
import { InsigniaPendientes } from "./cola";
import { AccesosDinamicos } from "./solicitudes-acceso/accesos-dinamicos";
import { ConfirmarConcesion } from "./solicitudes-acceso/confirmar-concesion";
import type { AccionDeAcceso } from "./solicitudes-acceso/confirmar-concesion";
import { DarAccesoForm } from "./solicitudes-acceso/dar-acceso-form";
import { InvitadosSinAcceso } from "./solicitudes-acceso/invitados-sin-acceso";
import { SolicitudItem } from "./solicitudes-acceso/solicitud-item";

const VISTAS = [
  { value: "pendiente", label: "Pendientes" },
  { value: "historico", label: "Todas" },
] as const;

/** Las opciones son las del hook; la app no pasa ninguna. */
export function SolicitudesAccesoCard(opciones: OpcionesSolicitudesAcceso) {
  const {
    vista,
    setVista,
    solicitudes,
    isLoading,
    error,
    reintentar,
    pendientes,
    limite,
    truncada,
    pendientesTruncado,
    grants,
    grantsLoading,
    grantsError,
    reintentarGrants,
    cambiarEstado,
    revocar,
  } = useSolicitudesAcceso(opciones);
  const darAcceso = useDarAcceso();

  // Lo que se concede o se revoca con un clic afecta a gente que no está en la
  // fila (todo un dominio, o quien recibe el correo): pasa por una confirmación
  // que lo dice. Conceder un email y descartar no abren nada nuevo y van directo.
  const [porConfirmar, setPorConfirmar] = useState<AccionDeAcceso | null>(null);

  const confirmar = (accion: AccionDeAcceso) => {
    setPorConfirmar(null);
    if (accion.tipo === "revocar") revocar.mutate(accion.grantId);
    else if (accion.tipo === "volver-a-conceder")
      darAcceso.mutate({ kind: accion.kind, value: accion.value, volver_a_conceder: true });
    else cambiarEstado.mutate({ id: accion.solicitudId, estado: "atendida", notificar: true, conceder: "domain" });
  };

  return (
    <Panel>
      <PanelTitle
        title={
          <span className="inline-flex items-center gap-2">
            Solicitudes de acceso
            {pendientes ? <InsigniaPendientes n={pendientes} truncado={pendientesTruncado} /> : null}
          </span>
        }
      />
      <p className="text-tf-meta text-muted-foreground mb-3">
        Peticiones enviadas desde la web pública. «Conceder email y avisar» activa el acceso antes de enviar el correo.
        Conceder un dominio abre el acceso a todas sus cuentas: resérvalo para clientes aprobados.
      </p>
      {/* El conmutador, y no un filtro sobre lo ya descargado: cada vista es
          su propia consulta al servidor, que es el único sitio donde el
          recorte se puede aplicar sin perder filas por el camino. */}
      <Segmented
        aria-label="Qué solicitudes se listan"
        value={vista}
        options={VISTAS}
        onChange={setVista}
        className="mb-3"
      />
      {isLoading && <Skeleton className="h-24 w-full" />}
      {error ? (
        <PanelError variant="inline" title="No se pudieron cargar las solicitudes" error={error} onRetry={reintentar} />
      ) : null}
      {!isLoading && !error && solicitudes.length === 0 && (
        <PanelEmpty
          size="linea"
          title={
            vista === "pendiente" ? "No queda ninguna solicitud pendiente" : "Todavía no ha llegado ninguna solicitud"
          }
          hint={
            vista === "pendiente"
              ? "En «Todas» está el histórico."
              : "Aparecerán aquí las que se envíen desde la web pública."
          }
        />
      )}
      {!isLoading && !error && truncada && (
        <p className="text-muted-foreground text-tf-meta mb-3">
          Se muestran las {limite} más recientes: hay más de las que caben en una respuesta. Usa «Pendientes» para no
          perder ninguna sin atender.
        </p>
      )}
      {!isLoading && !error && solicitudes.length > 0 && (
        <ul className="divide-divider divide-y">
          {solicitudes.map((solicitud) => (
            <SolicitudItem
              key={solicitud.id}
              solicitud={solicitud}
              ocupado={cambiarEstado.isPending}
              onCambiarEstado={(vars) => {
                if (vars.conceder !== "domain") {
                  cambiarEstado.mutate(vars);
                  return;
                }
                setPorConfirmar({
                  tipo: "conceder-dominio",
                  solicitudId: vars.id,
                  email: solicitud.email,
                  dominio: solicitud.email.slice(solicitud.email.lastIndexOf("@") + 1),
                });
              }}
            />
          ))}
        </ul>
      )}
      <InvitadosSinAcceso />
      <DarAccesoForm />
      <AccesosDinamicos
        grants={grants}
        isLoading={grantsLoading}
        error={grantsError}
        onRetry={reintentarGrants}
        revocando={revocar.isPending}
        onRevocar={(grantId) => {
          const grant = grants?.find((g) => g.id === grantId);
          if (grant) setPorConfirmar({ tipo: "revocar", grantId, kind: grant.kind, value: grant.value });
        }}
        concediendo={darAcceso.isPending}
        onVolverAConceder={({ kind, value }) => setPorConfirmar({ tipo: "volver-a-conceder", kind, value })}
      />
      <ConfirmarConcesion
        accion={porConfirmar}
        ocupado={cambiarEstado.isPending || revocar.isPending || darAcceso.isPending}
        onCancelar={() => setPorConfirmar(null)}
        onConfirmar={confirmar}
      />
    </Panel>
  );
}
