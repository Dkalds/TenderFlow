"use client";

import { Button } from "@/components/ui/button";
import { useAsistente } from "@/lib/asistente-store";
import { ICONO_CONCEPTO } from "@/lib/iconos";

const Icono = ICONO_CONCEPTO.ia;

/** Quien se acerca al botón va a preguntar: el panel y el hilo se piden ya. */
const precargar = () =>
  void import("@/components/asistente/asistente-panel").then((modulo) => modulo.precargarHilo()).catch(() => undefined);

/** Abre el asistente sobre todas las licitaciones. En una barra estrecha queda el icono. */
export function BotonPreguntar() {
  const abrir = useAsistente((s) => s.abrir);
  return (
    <Button
      variant="ghost"
      size="sm"
      onClick={() => abrir({ contexto: { expedientes: [], origen: null } })}
      onPointerEnter={precargar}
      onFocus={precargar}
      className="flex-none max-md:mr-2"
    >
      <Icono aria-hidden="true" />
      <span className="@max-3xl/barra:sr-only">Preguntar</span>
    </Button>
  );
}
