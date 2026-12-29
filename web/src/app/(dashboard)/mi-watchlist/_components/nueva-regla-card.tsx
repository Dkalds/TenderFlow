"use client";

import dynamic from "next/dynamic";
import { useId, type ComponentProps } from "react";
import { ChevronDown } from "lucide-react";
import { Panel } from "@/components/console/panel";
import { cn } from "@/lib/utils";

// El formulario, sus selectores y la simulación no se descargan mientras esté plegado.
const FormularioNuevaRegla = dynamic(() => import("./formulario-nueva-regla").then((m) => m.FormularioNuevaRegla), {
  loading: () => <p className="text-tf-meta text-muted-foreground">Cargando formulario…</p>,
});

export function NuevaReglaCard({
  open,
  onToggle,
  ...props
}: ComponentProps<typeof FormularioNuevaRegla> & { open: boolean; onToggle: () => void }) {
  const cuerpoId = useId();
  return (
    <Panel className="p-0">
      <h2>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={open ? cuerpoId : undefined}
          onClick={onToggle}
          className="tf-pressable text-tf-body flex w-full items-center gap-2 rounded-xl px-4 py-3 text-left font-semibold"
        >
          Nueva regla de seguimiento
          <ChevronDown
            aria-hidden="true"
            className={cn("text-muted-foreground ml-auto h-4 w-4 flex-none transition-[rotate]", !open && "-rotate-90")}
          />
        </button>
      </h2>
      {open && (
        <div id={cuerpoId} className="border-divider border-t px-4 pt-3.5 pb-4">
          <FormularioNuevaRegla {...props} />
        </div>
      )}
    </Panel>
  );
}
