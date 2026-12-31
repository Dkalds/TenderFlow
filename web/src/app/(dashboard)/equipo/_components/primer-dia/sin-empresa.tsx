"use client";

import * as React from "react";
import type { Organization } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import { useSaltoAlPanel } from "../../_hooks/use-salto-al-panel";
import { ponerAncla } from "../../_lib/ancla";
import { anclaDe } from "../../_lib/editores";
import { PrimerasLicitaciones } from "../empresa/primeras-licitaciones";
import { ENLACE } from "../personas/ficha-persona";
import { PrimerDia } from "./primer-dia";

/** Empresa sin empresa: crearla y, en el espacio personal, lo que se puede hacer sin ella. */
export function SinEmpresa({
  organizacion,
  canManage,
  ...primerDia
}: React.ComponentProps<typeof PrimerDia> & { organizacion: Organization; canManage: boolean }) {
  const contenido = React.useRef<HTMLDivElement>(null);
  useSaltoAlPanel(contenido, organizacion.id);
  const enlace = cn(ENLACE, "cursor-pointer");
  return (
    <div className="h-full overflow-y-auto">
      <div ref={contenido} className="flex min-h-full flex-col">
        <PrimerDia organizacion={organizacion} {...primerDia} />
        {organizacion.is_personal ? (
          <>
            <PrimerasLicitaciones canManage={canManage}>
              <p className="text-tf-body text-muted-foreground">También puedes empezar por tu cuenta, sin equipo.</p>
            </PrimerasLicitaciones>
            <div className="text-tf-body flex flex-wrap gap-x-6 gap-y-3 px-4 py-6 md:px-7">
              <button type="button" className={enlace} onClick={() => ponerAncla(anclaDe("biblioteca"))}>
                Abrir tu biblioteca
              </button>
              <button type="button" className={enlace} onClick={() => ponerAncla(anclaDe("ambito"))}>
                Elegir tus tecnologías
              </button>
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}
