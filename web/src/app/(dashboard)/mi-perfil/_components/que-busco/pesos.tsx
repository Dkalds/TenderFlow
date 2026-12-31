"use client";

/** Qué pesa más al puntuar: un reparto de un clic, o cinco puntos arriba y abajo. */

import { Minus, Plus } from "lucide-react";
import { BarraPct } from "@/components/console/dibujos";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { AYUDA_CAMPO, ETIQUETA_CAMPO } from "@/components/ui/field";
import { Switch } from "@/components/ui/switch";
import type { Perfil } from "../../_hooks/use-perfil-scoring";
import { DEFAULT_WEIGHTS, moverPeso, PENALIZACIONES, REPARTOS, repartoActivo, WEIGHT_LABELS } from "../../_lib/pesos";

export function QuePesaMas({ perfil }: { perfil: Perfil }) {
  const { weights } = perfil.valores;
  const activo = repartoActivo(weights);
  const penaliza = weights.organo_anula_frecuente > 0;

  return (
    <Panel>
      <PanelTitle as="h2" title="Qué pesa más" />
      <div role="group" aria-label="Repartos de un clic" className="flex flex-wrap gap-1.5">
        {REPARTOS.map(({ clave, nombre, pesos }) => (
          <Button
            key={clave}
            size="sm"
            variant={activo === clave ? "tinted" : "quiet"}
            aria-pressed={activo === clave}
            onClick={() => perfil.cambiar({ weights: { ...weights, ...pesos } })}
          >
            {nombre}
          </Button>
        ))}
      </div>
      <ul aria-label="Puntos de cada criterio" className="mt-3">
        {Object.keys(DEFAULT_WEIGHTS).map((clave) => {
          const nombre = WEIGHT_LABELS[clave];
          const mover = (signo: 1 | -1) => moverPeso(weights, clave, signo);
          const [menos, mas] = [mover(-1), mover(1)];
          return (
            <li
              key={clave}
              className="text-tf-body grid min-h-9 grid-cols-[7rem_minmax(0,1fr)_1.75rem_auto] items-center gap-3"
            >
              <span>{nombre}</span>
              {/* El doble: con 50 puntos una dimensión ya manda sobre todas las demás juntas. */}
              <BarraPct pct={(weights[clave] ?? 0) * 2} />
              <span className="tf-tnum text-right font-semibold" aria-live="polite">
                {weights[clave] ?? 0}
              </span>
              <span className="flex gap-0.5">
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label={`Bajar ${nombre}`}
                  disabled={!menos}
                  onClick={() => menos && perfil.cambiar({ weights: menos })}
                >
                  <Minus aria-hidden="true" />
                </Button>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label={`Subir ${nombre}`}
                  disabled={!mas}
                  onClick={() => mas && perfil.cambiar({ weights: mas })}
                >
                  <Plus aria-hidden="true" />
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
      <div className="border-divider mt-3 flex items-start justify-between gap-4 border-t pt-3">
        <label htmlFor="mp-anula">
          <span className={ETIQUETA_CAMPO}>Penalizar órganos que anulan a menudo</span>
          <span className={`${AYUDA_CAMPO} mt-0.5 block text-pretty`}>
            Resta 8 puntos si dejan sin adjudicar uno de cada cuatro expedientes, con diez como mínimo en 24 meses.
          </span>
        </label>
        <Switch
          id="mp-anula"
          checked={penaliza}
          onCheckedChange={(si) =>
            perfil.cambiar({
              weights: { ...weights, organo_anula_frecuente: si ? PENALIZACIONES.organo_anula_frecuente : 0 },
            })
          }
        />
      </div>
    </Panel>
  );
}
