"use client";

/**
 * Tus datos: los derechos del RGPD sin escribir una petición a mano, llevárselos
 * (`GET /me/data`) y eliminar la cuenta (`DELETE /me`).
 *
 * El borrado pide escribir el correo literal, no un «¿estás seguro?»: es
 * irreversible y anonimiza todo el histórico, así que la confirmación tiene que
 * costar más que un clic accidental.
 */

import * as React from "react";
import { toast } from "@/lib/toast";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Aviso, Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useSession } from "@/lib/auth";
import { useEliminarMiCuenta, useExportarMisDatos } from "../../_hooks/use-datos-cuenta";
import { Fila, LISTA_FILAS } from "./fila";

function descargarZip(blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "outvey-mis-datos.zip";
  link.click();
  URL.revokeObjectURL(url);
  toast.success("Datos descargados");
}

const salir = () => {
  // Recarga completa a propósito: la cuenta ya no existe y la caché de React
  // Query y el `SessionProvider` tienen que arrancar sin sesión.
  window.location.href = "/login";
};

function EliminarCuenta({ email }: { email: string }) {
  const [escrito, setEscrito] = React.useState("");
  const eliminar = useEliminarMiCuenta();

  if (eliminar.data?.documentos_sin_borrar) {
    return (
      <Aviso
        tone="warning"
        role="alert"
        title="Tu cuenta se ha eliminado"
        action={
          <Button size="sm" variant="outline" onClick={salir}>
            Salir
          </Button>
        }
      >
        {eliminar.data.message}
      </Aviso>
    );
  }

  return (
    <div className="space-y-3">
      <div className="text-tf-body text-muted-foreground max-w-[62ch] space-y-2 text-pretty">
        <p>
          Anonimiza tu histórico y revoca todas tus claves de API y sesiones. Si quieres conservar una copia, descarga
          tus datos antes.
        </p>
        <p>
          De tu organización personal borra los documentos que haya en la biblioteca y las copias que añadiste a tus
          oportunidades. Los demás adjuntos de tus oportunidades no se borran, ni las copias de documentos que ya habías
          quitado de la biblioteca. Lo que subiste a una organización compartida se queda en ella.
        </p>
      </div>
      <Field
        htmlFor="confirm-email"
        label={
          <>
            Escribe <span className="font-mono break-all">{email}</span> para confirmar
          </>
        }
      >
        <Input
          id="confirm-email"
          value={escrito}
          onChange={(event) => setEscrito(event.target.value)}
          placeholder={email}
          autoComplete="off"
        />
      </Field>
      {/* Sesión antigua, o único propietario de una organización: los dos fallos
          tienen arreglo, y un «no se pudo eliminar la cuenta» no lo decía. */}
      <ErrorDeAccion error={eliminar.error} accion="eliminar tu cuenta" />
      <Button
        variant="destructive"
        disabled={escrito.trim().toLowerCase() !== email.toLowerCase() || eliminar.isPending || eliminar.isSuccess}
        onClick={() =>
          eliminar.mutate(undefined, {
            onSuccess: ({ documentos_sin_borrar }) => {
              if (documentos_sin_borrar) return;
              toast.success("Cuenta eliminada");
              salir();
            },
          })
        }
      >
        {eliminar.isPending ? "Eliminando…" : "Eliminar mi cuenta definitivamente"}
      </Button>
    </div>
  );
}

/** Adonde lleva la antigua `/mi-cuenta`. */
export const ANCLA_TUS_DATOS = "tus-datos";

export function TusDatos() {
  const { user } = useSession();
  const exportar = useExportarMisDatos();
  const [eliminando, setEliminando] = React.useState(false);

  return (
    <Panel id={ANCLA_TUS_DATOS} className="scroll-mt-4">
      <PanelTitle as="h2" title="Tus datos" />
      <ul className={LISTA_FILAS}>
        <Fila
          titulo="Llevártelos"
          detalle="Tu perfil, Watchlist, vistas, alertas y actividad en un ZIP. De tu biblioteca personal va la lista; los ficheros se descargan en Equipo."
          accion={
            <Button
              size="sm"
              variant="outline"
              aria-label="Descargar mis datos"
              disabled={exportar.isPending}
              onClick={() => exportar.mutate(undefined, { onSuccess: descargarZip })}
            >
              {exportar.isPending ? "Preparando…" : "Descargar"}
            </Button>
          }
        >
          {exportar.error && <ErrorDeAccion error={exportar.error} accion="descargar tus datos" />}
        </Fila>
        {user?.email && (
          <Fila
            titulo="Eliminar la cuenta"
            detalle="No se puede deshacer."
            accion={
              <Button
                size="sm"
                variant="ghost"
                className="text-destructive hover:bg-destructive/5"
                aria-label={eliminando ? "Cancelar la eliminación" : "Eliminar la cuenta"}
                aria-expanded={eliminando}
                onClick={() => setEliminando((antes) => !antes)}
              >
                {eliminando ? "Cancelar" : "Eliminar"}
              </Button>
            }
          >
            {eliminando && <EliminarCuenta email={user.email} />}
          </Fila>
        )}
      </ul>
    </Panel>
  );
}
