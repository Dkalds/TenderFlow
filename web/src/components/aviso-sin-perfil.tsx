import { Aviso, EnlaceIr } from "@/components/console/panel";
import type { ScoringSignals } from "@/hooks/use-radar";

/** Con `perfil: "error"` calla: de eso ya avisa el Radar. */
export function faltaPerfil(signals: ScoringSignals | null | undefined): boolean {
  return signals?.afinidad_origen === "ninguno" && signals.perfil === "ok";
}

/**
 * La puntuación se calculó sin saber a qué se dedica la empresa. Dice «no nos
 * consta» y no «no lo has dicho»: `ninguno` también sale si falla la lectura de
 * la organización, y la API no lo distingue.
 */
export function AvisoSinPerfil({
  signals,
  variant,
  className,
}: {
  signals: ScoringSignals | null | undefined;
  variant?: "bloque" | "banda";
  className?: string;
}) {
  if (!faltaPerfil(signals)) return null;
  return (
    <Aviso
      role="note"
      variant={variant}
      className={className}
      action={<EnlaceIr href="/mi-perfil">Completar mi perfil</EnlaceIr>}
    >
      No nos consta a qué se dedica tu empresa: la puntuación no mide si el trabajo encaja con lo que haces.
    </Aviso>
  );
}
