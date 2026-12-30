"use client";

/**
 * El selector de causa con su nota: lo que piden las vías de retirar que no
 * tienen ya un texto propio. Va aparte de `selector-causa` porque todas se cargan
 * a demanda, y junto a él pesaba en la primera carga de la ficha.
 */
import { SelectorCausa, type CausaRetirada, type Retirada } from "@/components/pursuits/selector-causa";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export function CamposRetirada({
  codigo,
  nota,
  onCambiar,
  disabled,
  className,
}: {
  codigo: CausaRetirada | null;
  nota: string;
  onCambiar: (cambio: Partial<Retirada>) => void;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("space-y-2", className)}>
      <SelectorCausa codigo={codigo} onElegir={(elegido) => onCambiar({ codigo: elegido })} disabled={disabled} />
      <Input
        aria-label="Nota de la retirada"
        placeholder="Algo que añadir (opcional)"
        value={nota}
        maxLength={2000}
        disabled={disabled}
        onChange={(event) => onCambiar({ nota: event.target.value })}
      />
    </div>
  );
}
