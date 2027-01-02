"use client";

import { type MontajeDiferido, useMontajeDiferido } from "@/components/ui/carga-diferida";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { Pursuit } from "@/hooks/use-pursuits";
import { FASES, faseDe, type FaseKey } from "../_lib/fases";
import { bloqueoDeFase, resultadosPermitidos } from "../_lib/flujo";
import { BotonMover } from "./mover-menu";

/**
 * Lista las seis fases, con las que el flujo no permite deshabilitadas: así se
 * ve el orden entero y cuál es el único paso posible. Cuando cerrar solo puede
 * ser retirarla, la opción lo dice. Los puntos suspensivos son las que preguntan
 * antes de mover.
 */
export function MoverMenuOpciones({
  pursuit,
  onMover,
  ...montaje
}: { pursuit: Pursuit; onMover: (destino: FaseKey) => void } & MontajeDiferido) {
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  const actual = faseDe(pursuit.status);
  const soloRetirar = resultadosPermitidos(pursuit).every((resultado) => resultado === "withdrawn");
  return (
    <DropdownMenu defaultOpen={abiertoAlMontar}>
      <DropdownMenuTrigger asChild>
        <BotonMover ref={disparador} pursuit={pursuit} />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {FASES.map((fase) => (
          <DropdownMenuItem
            key={fase.key}
            disabled={fase.key === actual || bloqueoDeFase(pursuit, fase.key) !== null}
            onSelect={() => onMover(fase.key)}
          >
            {fase.key === "cerrada"
              ? soloRetirar
                ? "Retirar…"
                : "Cerrar…"
              : fase.key === "submitted" && fase.key !== actual
                ? `${fase.titulo}…`
                : fase.titulo}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
