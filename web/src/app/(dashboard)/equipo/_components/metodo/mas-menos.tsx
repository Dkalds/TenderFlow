import { Minus, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const BOTON = "bg-card size-11 flex-none md:size-9";

/** Un paso arriba o abajo, con lo que vale en medio. */
export function MasMenos({
  nombre,
  valor,
  paso = 1,
  min = 0,
  max,
  onCambiar,
  children,
}: {
  /** De qué es: «Encaje», «Leer el pliego». */
  nombre: string;
  valor: number;
  paso?: number;
  min?: number;
  max: number;
  onCambiar: (nuevo: number) => void;
  children: React.ReactNode;
}) {
  return (
    <span className="flex items-center gap-1.5">
      <Button
        type="button"
        variant="outline"
        size="icon"
        className={BOTON}
        aria-label={`${nombre}: menos`}
        disabled={valor <= min}
        onClick={() => onCambiar(Math.max(min, valor - paso))}
      >
        <Minus aria-hidden="true" />
      </Button>
      {children}
      <Button
        type="button"
        variant="outline"
        size="icon"
        className={BOTON}
        aria-label={`${nombre}: más`}
        disabled={valor >= max}
        onClick={() => onCambiar(Math.min(max, valor + paso))}
      >
        <Plus aria-hidden="true" />
      </Button>
    </span>
  );
}

/** El número de en medio cuando también se puede escribir. Vacío es `null`. */
export function CampoEntero({
  nombre,
  valor,
  max,
  onCambiar,
  className,
}: {
  nombre: string;
  valor: number | null;
  max: number;
  onCambiar: (nuevo: number | null) => void;
  className?: string;
}) {
  return (
    <Input
      aria-label={nombre}
      inputMode="numeric"
      value={valor ?? ""}
      onChange={({ target }) => {
        const cifras = target.value.replace(/\D/g, "").slice(0, 3);
        onCambiar(cifras ? Math.min(max, Number(cifras)) : null);
      }}
      className={cn("bg-card tf-tnum h-11 w-13 px-1 text-center font-semibold md:h-9", className)}
    />
  );
}
