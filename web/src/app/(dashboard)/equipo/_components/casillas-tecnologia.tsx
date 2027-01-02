"use client";

import { Checkbox } from "@/components/ui/checkbox";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn } from "@/lib/utils";
import { contratosEnTexto } from "../_lib/primer-dia";

/** Una casilla por tecnología; con los contratos ganados en cada una, si se saben. */
export function CasillasTecnologia({
  familias,
  elegidas,
  onElegir,
  disabled,
  className,
}: {
  familias: readonly { tecnologia: string; contratos?: number }[];
  elegidas: string[];
  onElegir: (tecnologias: string[]) => void;
  disabled?: boolean;
  className?: string;
}) {
  return (
    // Con su cuenta, una por línea: en dos columnas los nombres largos se parten en tres.
    <div className={cn("grid gap-x-4", !familias.some(({ contratos }) => contratos) && "sm:grid-cols-2", className)}>
      {familias.map(({ tecnologia, contratos }) => {
        const nombre = [nombreTecnologia(tecnologia), contratos && contratosEnTexto(contratos)]
          .filter(Boolean)
          .join(" · ");
        return (
          <label key={tecnologia} className="text-tf-body flex min-h-9 cursor-pointer items-center gap-2 py-1.5">
            <Checkbox
              checked={elegidas.includes(tecnologia)}
              disabled={disabled}
              onCheckedChange={(marcada) =>
                onElegir(marcada ? [...elegidas, tecnologia] : elegidas.filter((una) => una !== tecnologia))
              }
              aria-label={nombre}
            />
            {nombre}
          </label>
        );
      })}
    </div>
  );
}
