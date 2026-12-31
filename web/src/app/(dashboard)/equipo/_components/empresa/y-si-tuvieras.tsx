"use client";

import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { Checkbox } from "@/components/ui/checkbox";
import type { Schemas } from "@/lib/api-types";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatNumber } from "@/lib/utils";
import { type Alcance, concursosDe, estadoCon, loQueAbre } from "../../_lib/alcance";
import { ENLACE } from "../personas/ficha-persona";
import type { Mirada } from "./ciudad";
import { DetalleConcurso, DetalleTecnologia } from "./detalle";

/** Marca lo que podrías conseguir y mira qué concursos se abren; debajo, el que tengas elegido. */
export function YSiTuvieras({
  alcance,
  marcadas,
  onMarcar,
  mirada,
  yaDeclarados,
  sugerida,
  onAnadirReferencia,
}: {
  alcance: Alcance;
  marcadas: ReadonlySet<string>;
  onMarcar: (opcion: string) => void;
  mirada: Mirada | null;
  /** Nombres de lo ya declarado: lo que se propone de ahí es renovarlo. */
  yaDeclarados: readonly string[];
  /** Un contrato ganado y sin declarar, que serviría de referencia. */
  sugerida?: Schemas["OrganizationReferencia"];
  onAnadirReferencia?: () => void;
}) {
  const concursos = concursosDe(alcance);
  const edificio = alcance.tecnologias?.find(({ tecnologia }) => tecnologia === mirada?.tecnologia);
  const concurso = edificio?.licitaciones?.find(({ id_externo }) => id_externo === mirada?.concurso);
  return (
    <section aria-labelledby="y-si-tuvieras" className={cn(SUPERFICIE_PANEL, "p-4 md:p-5.5")}>
      <h2 id="y-si-tuvieras" className="font-display text-tf-title font-semibold">
        ¿Y si tuvieras…?
      </h2>
      {alcance.opciones?.length ? (
        <ul className="mt-4 space-y-2">
          {alcance.opciones.map(({ id, nombre, piden }) => {
            const abre = loQueAbre(concursos, marcadas, id);
            const marcada = marcadas.has(id);
            return (
              <li key={id}>
                <label
                  className={cn(
                    "text-tf-body flex min-h-12 cursor-pointer items-center gap-3 rounded-md px-3 py-2.5 font-medium transition-colors",
                    marcada ? "bg-sol text-sol-foreground" : "bg-secondary hover:bg-accent",
                  )}
                >
                  <Checkbox
                    checked={marcada}
                    onCheckedChange={() => onMarcar(id)}
                    aria-label={`${nombre}: ${abre ? `abre ${abre} más` : `la piden ${piden}`}`}
                    className={cn(
                      "size-5",
                      marcada &&
                        "data-[state=checked]:border-sol-foreground data-[state=checked]:bg-sol-foreground data-[state=checked]:text-sol",
                    )}
                  />
                  <span className="min-w-0 flex-1 text-pretty">
                    {nombre}
                    {yaDeclarados.includes(nombre) ? ", renovada" : null}
                  </span>
                  <span
                    className={cn(
                      "tf-tnum flex-none",
                      abre ? "text-tf-lede font-semibold" : "text-tf-meta",
                      !marcada && (abre ? "text-success" : "text-muted-foreground"),
                    )}
                  >
                    {abre ? `+${formatNumber(abre)}` : `la piden ${formatNumber(piden)}`}
                  </span>
                </label>
                {id === "referencia" && sugerida && onAnadirReferencia ? (
                  <p className="text-tf-body text-warning px-3 pt-1.5">
                    Ganaste un contrato con {sugerida.organo}, sin declarar.{" "}
                    <button type="button" className={cn(ENLACE, "cursor-pointer")} onClick={onAnadirReferencia}>
                      Añádelo
                    </button>
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-tf-body text-muted-foreground mt-2 text-pretty">
          {alcance.sin_leer === alcance.total
            ? "Aún no sabemos qué piden los pliegos de estos concursos. En cuanto lo sepamos verás qué te abriría más."
            : "Ahora mismo no hay nada que acreditar que te abra más concursos."}
        </p>
      )}
      <div className="border-divider mt-4 border-t pt-4" aria-live="polite">
        {concurso ? (
          <DetalleConcurso concurso={concurso} estado={estadoCon(concurso, marcadas)} />
        ) : edificio ? (
          <DetalleTecnologia
            key={edificio.tecnologia}
            nombre={nombreTecnologia(edificio.tecnologia)}
            cumple={edificio.cumple}
            concursos={edificio.licitaciones ?? []}
            marcadas={marcadas}
          />
        ) : null}
      </div>
    </section>
  );
}
