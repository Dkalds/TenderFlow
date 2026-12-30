"use client";

/**
 * Por qué se retira una oportunidad, en un clic: el mismo selector en las
 * cuatro vías de retirar (cierre, NO-GO, Agenda y adjudicación publicada).
 *
 * Ninguna causa viene marcada: la que fuera puesta sería la que acabaría en el
 * reparto de retiradas y en los pesos que se proponen para el Radar.
 */
import { AYUDA_CAMPO, ETIQUETA_CAMPO } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { UpdatePursuitInput } from "@/hooks/use-pursuits";
import { MOTIVOS_RETIRADA } from "@/lib/motivos-perdida";
import { cn } from "@/lib/utils";

export type CausaRetirada = (typeof MOTIVOS_RETIRADA)[number]["codigo"];

/** Lo que se sabe de la retirada; la nota es siempre opcional. */
export interface Retirada {
  codigo: CausaRetirada;
  nota: string;
}

/** El PATCH que retira una oportunidad con su causa. */
export function cambioDeRetirada({ codigo, nota }: Retirada, expectedVersion: number) {
  return {
    status: "withdrawn",
    outcome: "cancelled",
    outcome_reason_code: codigo,
    ...(nota.trim() ? { outcome_reason: nota.trim() } : {}),
    expected_version: expectedVersion,
  } as const satisfies UpdatePursuitInput;
}

export function SelectorCausa({
  codigo,
  onElegir,
  disabled,
  className,
}: {
  codigo: CausaRetirada | null;
  onElegir: (codigo: CausaRetirada) => void;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <fieldset className={className} disabled={disabled}>
      <legend className={cn("mb-1.5", ETIQUETA_CAMPO)}>¿Por qué se retira?</legend>
      <div className="flex flex-wrap gap-1.5">
        {MOTIVOS_RETIRADA.map((opcion) => (
          <button
            key={opcion.codigo}
            type="button"
            aria-pressed={codigo === opcion.codigo}
            onClick={() => onElegir(opcion.codigo)}
            className={cn(
              "tf-pressable text-tf-meta h-7 rounded-md border px-2 disabled:opacity-50",
              codigo === opcion.codigo
                ? "border-primary-line bg-primary-selected text-primary font-semibold"
                : "border-input text-muted-foreground hover:text-foreground",
            )}
          >
            {opcion.etiqueta}
          </button>
        ))}
      </div>
      <p aria-live="polite" className={cn("mt-1.5", AYUDA_CAMPO)}>
        {MOTIVOS_RETIRADA.find((opcion) => opcion.codigo === codigo)?.ayuda ?? "Elige una causa para poder retirar."}
      </p>
    </fieldset>
  );
}

/** El selector con su nota: lo que piden las vías que no tienen ya un texto propio. */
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
