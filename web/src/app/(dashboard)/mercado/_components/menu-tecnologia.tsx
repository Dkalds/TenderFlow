"use client";

import { useState } from "react";

import { ROTULO_DATO } from "@/components/console/panel";
import { useMontajeDiferido, type MontajeDiferido } from "@/components/ui/carga-diferida";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { mil, type Ambito } from "../_lib/cifras";
import { GRUPOS } from "../_lib/tecnologias";
import { BotonTecnologia } from "./selector-tecnologia";

/** El menú del selector: toda la tecnología, los fabricantes y los tipos de proyecto, con cuántas hay. */
export function MenuTecnologia({
  ambitos,
  elegido,
  onElegir,
  ...montaje
}: {
  ambitos: readonly Ambito[];
  elegido: Ambito;
  onElegir: (codigo: string) => void;
} & MontajeDiferido) {
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  const [abierto, setAbierto] = useState(abiertoAlMontar);

  const opcion = (a: Ambito) => (
    <button
      key={a.codigo}
      type="button"
      aria-pressed={a === elegido}
      onClick={() => {
        setAbierto(false);
        onElegir(a.codigo);
      }}
      className={cn(
        "text-tf-body hover:bg-primary-hover flex min-h-9 w-full cursor-pointer items-center justify-between gap-3 rounded-sm px-2.5 text-left transition-colors focus-visible:-outline-offset-2 max-md:min-h-11",
        a === elegido && "bg-primary-selected font-semibold",
      )}
    >
      {a.nombre}
      <span className="text-tf-meta text-muted-foreground font-normal">{mil(a.actual)}</span>
    </button>
  );

  return (
    <Popover open={abierto} onOpenChange={setAbierto}>
      <PopoverTrigger asChild>
        <BotonTecnologia ref={disparador} elegido={elegido} />
      </PopoverTrigger>
      <PopoverContent
        aria-label="Qué tecnología miras"
        collisionPadding={16}
        className="w-140 max-w-[calc(100vw-2rem)]"
      >
        {opcion(ambitos[0])}
        <div className="grid gap-x-2 md:grid-cols-[1fr_1.25fr]">
          {GRUPOS.filter(({ clave }) => clave !== "cpv").map(({ clave, rotulo }) => (
            <div key={clave} role="group" aria-label={rotulo}>
              <p className={cn(ROTULO_DATO, "px-2.5 pt-3 pb-1")}>{rotulo}</p>
              {ambitos.filter((a) => a.grupo === clave).map(opcion)}
            </div>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}
