"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";

/** Quita el perfil propio, en dos pasos. */
export function EliminarPerfil({
  compartido,
  eliminando,
  onEliminar,
}: {
  /** Lo usan también los miembros sin perfil propio: borrarlo se lo quita. */
  compartido: boolean;
  eliminando: boolean;
  onEliminar: () => void;
}) {
  const [confirmando, setConfirmando] = useState(false);
  if (!confirmando) {
    return (
      <Button
        size="sm"
        variant="ghost"
        disabled={eliminando}
        onClick={() => setConfirmando(true)}
        className="text-destructive hover:bg-destructive/5 -ml-2.5"
      >
        {eliminando ? "Eliminando…" : "Eliminar mi perfil"}
      </Button>
    );
  }
  return (
    <div role="group" aria-label="Confirmar eliminación del perfil" className="space-y-2">
      <p className="text-tf-meta text-muted-foreground text-pretty">
        ¿Eliminar tu perfil?
        {compartido && " Quien lo usa en tu organización también dejará de tenerlo."} El Radar usará{" "}
        {compartido ? "otro" : "el"} compartido de tu organización o, si no lo hay, los pesos globales.
      </p>
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="destructive"
          disabled={eliminando}
          onClick={() => {
            setConfirmando(false);
            onEliminar();
          }}
        >
          Sí, eliminar
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setConfirmando(false)}>
          Cancelar
        </Button>
      </div>
    </div>
  );
}
