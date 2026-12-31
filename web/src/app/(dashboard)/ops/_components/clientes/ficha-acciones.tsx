"use client";

import { useState } from "react";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Button } from "@/components/ui/button";
import { useAccionDeCuenta, type AccionDeCuenta, type Ficha } from "../../_hooks/use-ficha-usuario";

/** Qué hace cada acción, dicho antes de confirmarla. */
const ACCIONES: Record<AccionDeCuenta, { rotulo: string; explicacion: string }> = {
  send_password_link: {
    rotulo: "Mandar enlace de contraseña",
    explicacion:
      "Le llega un correo, que dice que lo manda el administrador, con un enlace para crear o cambiar su contraseña. Caduca en 30 minutos. Al usarlo se cierran sus sesiones y dejan de valer sus claves de API.",
  },
  revoke_sessions: {
    rotulo: "Cerrar sus sesiones",
    explicacion:
      "Sale de Outvey en todos sus dispositivos y se desconectan los asistentes que tenga enlazados. Su contraseña no cambia.",
  },
  unlock_login: {
    rotulo: "Quitar el bloqueo",
    explicacion:
      "Olvida sus fallos de contraseña y de código para que pueda volver a probar ya. El tope por conexión —5 fallos en 5 minutos desde la misma red— no se puede quitar: caduca solo.",
  },
  remove_totp: {
    rotulo: "Quitar la verificación en dos pasos",
    explicacion:
      "Podrá entrar sin el código. Hazlo cuando hayas comprobado que quien te lo pide es su titular. Se cierran sus sesiones y se le avisa por correo.",
  },
};

export function FichaAcciones({ persona }: { persona: Ficha }) {
  const accion = useAccionDeCuenta(persona.id);
  const [confirmando, setConfirmando] = useState<AccionDeCuenta | null>(null);
  const { ficha } = persona;

  const disponibles: AccionDeCuenta[] = ["send_password_link", "unlock_login"];
  if (ficha.sesiones_abiertas > 0 || ficha.conexiones_mcp > 0) disponibles.push("revoke_sessions");
  if (ficha.verificacion_dos_pasos) disponibles.push("remove_totp");

  if (confirmando) {
    const { rotulo, explicacion } = ACCIONES[confirmando];
    return (
      <div className="space-y-3">
        <p className="text-tf-body font-medium">{rotulo}</p>
        <p className="text-tf-meta text-muted-foreground max-w-prose">{explicacion}</p>
        <ErrorDeAccion error={accion.error} accion={rotulo.toLowerCase()} />
        <div className="flex flex-wrap gap-1.5">
          <Button
            variant={confirmando === "remove_totp" ? "destructive" : "default"}
            size="sm"
            disabled={accion.isPending}
            onClick={() => accion.mutate(confirmando, { onSuccess: () => setConfirmando(null) })}
          >
            Sí, {rotulo.toLowerCase()}
          </Button>
          <Button variant="ghost" size="sm" disabled={accion.isPending} onClick={() => setConfirmando(null)}>
            Cancelar
          </Button>
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {disponibles.map((cual) => (
        <Button
          key={cual}
          variant="outline"
          size="sm"
          onClick={() => {
            accion.reset();
            setConfirmando(cual);
          }}
        >
          {ACCIONES[cual].rotulo}
        </Button>
      ))}
    </div>
  );
}
