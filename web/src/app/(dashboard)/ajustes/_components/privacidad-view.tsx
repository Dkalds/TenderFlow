"use client";

/**
 * Privacidad — derechos GDPR ejercitables sin escribir una petición a mano.
 *
 * `GET /me/data` (export completo en ZIP) y `DELETE /me` (anonimización y
 * borrado) existían desde hacía tiempo sin ninguna superficie: ejercer un
 * derecho reconocido por ley exigía usar curl. Esta pantalla es esa superficie.
 *
 * El borrado pide escribir el email literal, no un "¿estás seguro?": es
 * irreversible y anonimiza todo el histórico del usuario, así que la
 * confirmación tiene que costar más que un clic accidental.
 *
 * Es el cuerpo de la antigua `/mi-cuenta`, que redirige aquí. Vive en un
 * componente y no en el `page.tsx` de la ruta por el mismo motivo que las vistas
 * de Ops: un `page.tsx` importado por otro módulo es a la vez boundary de ruta y
 * componente, y Next no puede tratarlo como lo primero.
 */

import * as React from "react";
import { Download } from "lucide-react";
import { toast } from "@/lib/toast";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Aviso, Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useSession } from "@/lib/auth";
import { useEliminarMiCuenta, useExportarMisDatos } from "../_hooks/use-datos-cuenta";

function descargarZip(blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "tenderflow-mis-datos.zip";
  link.click();
  URL.revokeObjectURL(url);
  toast.success("Datos descargados");
}

function ExportCard() {
  const exportar = useExportarMisDatos();

  return (
    <Panel>
      <PanelTitle title="Exportar mis datos" as="h2" />
      <p className="text-tf-meta text-muted-foreground mb-3">
        Descarga un ZIP con todo lo que TenderFlow guarda de tu cuenta: perfil, Watchlist, vistas guardadas, reglas de
        alerta y registro de actividad. De tu biblioteca personal va la lista de documentos; los ficheros se descargan
        en Equipo.
      </p>
      <div className="space-y-3">
        <Button
          size="sm"
          onClick={() => exportar.mutate(undefined, { onSuccess: descargarZip })}
          disabled={exportar.isPending}
          variant="outline"
        >
          <Download aria-hidden="true" />
          {exportar.isPending ? "Preparando…" : "Descargar mis datos"}
        </Button>
        <ErrorDeAccion error={exportar.error} accion="descargar tus datos" />
      </div>
    </Panel>
  );
}

function DeleteAccountCard({ email }: { email: string }) {
  const [confirmation, setConfirmation] = React.useState("");
  const eliminar = useEliminarMiCuenta();
  const matches = confirmation.trim().toLowerCase() === email.toLowerCase();

  const salir = () => {
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- recarga completa a propósito: la cuenta ya no existe y la caché de React Query y el SessionProvider tienen que arrancar sin sesión
    window.location.href = "/login";
  };

  const remove = () =>
    eliminar.mutate(undefined, {
      onSuccess: ({ documentos_sin_borrar }) => {
        if (documentos_sin_borrar) return;
        toast.success("Cuenta eliminada");
        salir();
      },
    });

  if (eliminar.data?.documentos_sin_borrar) {
    return (
      <Panel>
        <PanelTitle title="Tu cuenta se ha eliminado" as="h2" />
        <Aviso
          tone="warning"
          role="alert"
          action={
            <Button size="sm" variant="outline" onClick={salir}>
              Salir
            </Button>
          }
        >
          {eliminar.data.message}
        </Aviso>
      </Panel>
    );
  }

  return (
    <Panel tono="danger">
      <PanelTitle title="Eliminar mi cuenta" as="h2" />
      <p className="text-tf-meta text-muted-foreground mb-3">
        Anonimiza tu histórico y revoca todas tus claves de API y sesiones.{" "}
        <strong className="text-foreground">No se puede deshacer.</strong> Si quieres conservar una copia, exporta tus
        datos antes.
      </p>
      <p className="text-tf-meta text-muted-foreground mb-3">
        De tu organización personal borra los documentos que haya en la biblioteca y las copias que añadiste a tus
        oportunidades. Los demás adjuntos de tus oportunidades no se borran, ni las copias de documentos que ya habías
        quitado de la biblioteca. Lo que subiste a una organización compartida se queda en ella.
      </p>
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
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
          placeholder={email}
          autoComplete="off"
          className="max-w-sm"
        />
      </Field>
      <div className="mt-3 space-y-3">
        {/* Sesión antigua, o único propietario de una organización: los dos fallos
            tienen arreglo, y un «no se pudo eliminar la cuenta» no lo decía. */}
        <ErrorDeAccion error={eliminar.error} accion="eliminar tu cuenta" />
        <Button
          size="sm"
          variant="destructive"
          disabled={!matches || eliminar.isPending || eliminar.isSuccess}
          onClick={remove}
        >
          {eliminar.isPending ? "Eliminando…" : "Eliminar mi cuenta definitivamente"}
        </Button>
      </div>
    </Panel>
  );
}

export default function PrivacidadView() {
  const { user, isLoading } = useSession();

  if (isLoading) return <Skeleton className="h-40 w-full rounded-xl" />;

  return (
    <div className="space-y-4">
      <ExportCard />
      {user?.email && <DeleteAccountCard email={user.email} />}
    </div>
  );
}
