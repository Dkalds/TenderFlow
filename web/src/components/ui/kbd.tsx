import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * Una tecla o un atajo (`⌘K`, `Esc`, `J`). Mono porque es un identificador
 * (regla 2 de la casa), 11 px y la esquina pequeña de lo que va dentro de un
 * control; el color lo hereda de quien lo rodea. Había siete recetas a mano,
 * con tres rellenos y dos rellenos laterales distintos.
 */
function Kbd({ className, ...props }: React.ComponentProps<"kbd">) {
  return (
    <kbd
      className={cn(
        "inline-flex items-center rounded-sm border border-divider bg-muted px-1 py-0.5 font-mono text-tf-micro leading-none font-normal",
        className,
      )}
      {...props}
    />
  );
}

export { Kbd };
