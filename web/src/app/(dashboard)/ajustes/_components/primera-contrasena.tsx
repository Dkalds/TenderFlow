"use client";

/**
 * Lo que ve en lugar de «Cambiar contraseña» quien entró siempre con Google o
 * Microsoft: pide la actual, y esa persona no tiene ninguna.
 *
 * El enlace llega por correo y no hay formulario aquí a propósito: una sesión
 * dejada abierta no debe bastar para estrenar otra forma de entrar en la cuenta.
 */

import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Aviso } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { MyAccount } from "@/lib/api-types";
import { usePedirPrimeraContrasena } from "../_hooks/use-cambio-contrasena";
import { nombreDeProveedor } from "../_lib/proveedores";
import { BloqueAjuste } from "./bloque-ajuste";

export function PrimeraContrasena({ cuenta }: { cuenta: MyAccount }) {
  const pedir = usePedirPrimeraContrasena();
  const proveedor = cuenta.oauth_provider ? nombreDeProveedor(cuenta.oauth_provider) : null;

  return (
    <BloqueAjuste
      titulo="Contraseña"
      explicacion={
        <>
          <p>
            Tu cuenta no tiene contraseña{proveedor ? `: entras con ${proveedor}` : ""}. Con una podrás entrar también
            con tu correo.
          </p>
          <p>
            Te mandaremos un enlace para crearla; al usarlo se cierran todas tus sesiones y tus claves de API personales
            dejan de valer.
          </p>
        </>
      }
    >
      {pedir.isSuccess ? (
        <Aviso tone="success">
          Te hemos enviado el enlace{cuenta.email ? ` a ${cuenta.email}` : ""}. Si no lo ves, mira en el correo no
          deseado.
        </Aviso>
      ) : (
        <div className="space-y-3">
          <Button size="sm" variant="outline" disabled={pedir.isPending} onClick={() => pedir.mutate()}>
            {pedir.isPending ? "Enviando…" : "Enviarme el enlace"}
          </Button>
          <ErrorDeAccion error={pedir.error} accion="crear tu contraseña" />
        </div>
      )}
    </BloqueAjuste>
  );
}
