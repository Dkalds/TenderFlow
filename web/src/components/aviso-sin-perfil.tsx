import { Aviso, EnlaceIr } from "@/components/console/panel";
import { useRolActivo } from "@/hooks/use-organization";
import { faltaPerfil, type ScoringSignals } from "@/hooks/use-radar";

/**
 * La puntuación se calculó sin saber a qué se dedica la empresa. Dice «no nos
 * consta» y no «no lo has dicho»: `ninguno` también sale si falla la lectura de
 * la organización, y la API no lo distingue.
 */
export const SIN_PERFIL =
  "No nos consta a qué se dedica tu empresa: la puntuación no mide si el trabajo encaja con lo que haces.";

/** La nota de una ficha. En el Radar y el Resumen se pide ahí mismo (`PedirTecnologias`). */
export function AvisoSinPerfil({ signals }: { signals: ScoringSignals | null | undefined }) {
  const soloLee = useRolActivo() === "viewer";
  if (!faltaPerfil(signals)) return null;
  return (
    <Aviso role="note" action={!soloLee && <EnlaceIr href="/mi-perfil">Completar mi perfil</EnlaceIr>}>
      {SIN_PERFIL}
      {soloLee && " Pide a quien administra tu equipo que lo elija en Equipo."}
    </Aviso>
  );
}
