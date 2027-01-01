"use client";

import { ChevronDown, ListFilter, X } from "lucide-react";
import { useRef } from "react";

import { Button } from "@/components/ui/button";
import { Diferido } from "@/components/ui/carga-diferida";
import { cn } from "@/lib/utils";
import { TODO } from "../_hooks/use-mercado";
import { corto, type Ambito } from "../_lib/cifras";

const cargarMenu = () => import("./menu-tecnologia").then((modulo) => modulo.MenuTecnologia);
const ELEGIDA = "border-transparent bg-rail-foreground text-rail font-semibold hover:bg-foreground hover:text-rail";

/** El disparador, provisional y real: de qué es todo lo que se ve. */
export function BotonTecnologia({
  elegido,
  ...props
}: { elegido: Ambito | undefined } & React.ComponentProps<"button">) {
  const conTecnologia = elegido !== undefined && elegido.grupo !== "todo";
  return (
    <Button
      variant="outline"
      aria-haspopup="dialog"
      disabled={!elegido}
      className={cn("min-w-0 gap-2 px-3 max-md:h-11 max-md:flex-1", conTecnologia && ELEGIDA)}
      {...props}
    >
      <ListFilter aria-hidden="true" />
      <span className="truncate max-md:flex-1 max-md:text-left">
        {conTecnologia ? corto(elegido) : "Toda la tecnología"}
      </span>
      <ChevronDown aria-hidden="true" />
    </Button>
  );
}

/** Qué tecnología se mira en las tres pestañas. Sin `elegido`, aún no han llegado los datos. */
export function SelectorTecnologia({
  ambitos,
  elegido,
  onElegir,
}: {
  ambitos: readonly Ambito[];
  elegido: Ambito | undefined;
  onElegir: (codigo: string) => void;
}) {
  const grupo = useRef<HTMLDivElement>(null);
  return (
    <div ref={grupo} data-fila-propia="" className="flex min-w-0 gap-1.5 max-md:w-[calc(100vw-2rem)]">
      {elegido ? (
        <Diferido
          cargar={cargarMenu}
          props={{ ambitos, elegido, onElegir }}
          abreCon="clic"
          disparador={(eventos) => <BotonTecnologia elegido={elegido} aria-expanded={false} {...eventos} />}
        />
      ) : (
        <BotonTecnologia elegido={undefined} />
      )}
      {elegido && elegido.grupo !== "todo" && (
        <Button
          variant="outline"
          size="icon"
          className="flex-none max-md:size-11"
          aria-label={`Quitar ${corto(elegido)} y ver toda la tecnología`}
          onClick={() => {
            onElegir(TODO);
            // Este botón desaparece: el foco pasa al de al lado.
            grupo.current?.querySelector<HTMLElement>('[aria-haspopup="dialog"]')?.focus();
          }}
        >
          <X aria-hidden="true" />
        </Button>
      )}
    </div>
  );
}
