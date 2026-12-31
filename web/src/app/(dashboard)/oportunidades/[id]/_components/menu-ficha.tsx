"use client";

import * as React from "react";
import Link from "next/link";
import { Ellipsis } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { toast } from "@/lib/toast";
import { resultadosPermitidos } from "../../_lib/flujo";
import { useFicha, type Dialogo } from "./ficha-contexto";

/** Lo que se hace de vez en cuando con la oportunidad entera. Llega con `next/dynamic` porque trae Radix. */
export function MenuFicha({ className }: { className?: string }) {
  const { pursuit, salida, abrir } = useFicha();
  const editable = usePuedeEscribir();
  // El diálogo se abre con el menú ya cerrado y el foco de vuelta en el botón:
  // así, al cerrarlo, sabe a dónde volver.
  const elegido = React.useRef<Dialogo | null>(null);
  const alCerrar = () => {
    const dialogo = elegido.current;
    elegido.current = null;
    if (dialogo) requestAnimationFrame(() => abrir(dialogo));
  };
  const abrirAlCerrar = (dialogo: Dialogo) => () => {
    elegido.current = dialogo;
  };
  // F2.7 — el código de descarga, al pulsar: no hace falta para pintar la ficha.
  const descargar = () =>
    void import("@/lib/export")
      .then((modulo) => modulo.triggerDownload(`/api/v1/pursuits/${pursuit.id}/ficha.pdf`))
      .catch(() => toast.error("No se pudo descargar el fichero", { description: "Recarga la página y repítelo." }));
  // Cuando la acción principal ya abre ese diálogo, no se repite aquí.
  const seRetira = salida.salida.accion?.tipo === "avanzar" && resultadosPermitidos(pursuit).length > 0;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" size="icon" aria-label="Más acciones" className={className}>
          <Ellipsis aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent onCloseAutoFocus={alCerrar}>
        <DropdownMenuItem onSelect={abrirAlCerrar("comite")}>Presentar al comité</DropdownMenuItem>
        <DropdownMenuItem onSelect={descargar}>Descargar PDF</DropdownMenuItem>
        <DropdownMenuItem asChild>
          <Link href={`/detalle?lic=${encodeURIComponent(pursuit.licitacion_id)}`}>Ver la licitación</Link>
        </DropdownMenuItem>
        {editable ? (
          <>
            <DropdownMenuItem onSelect={abrirAlCerrar("responsable")}>
              {pursuit.responsible_name ? "Cambiar de responsable" : "Asignar responsable"}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={abrirAlCerrar("campos")}>Editar todos los campos</DropdownMenuItem>
            {seRetira ? <DropdownMenuItem onSelect={abrirAlCerrar("cerrar")}>Retirar…</DropdownMenuItem> : null}
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
