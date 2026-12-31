"use client";

/**
 * Mi perfil — qué buscas, qué te interrumpe y tu cuenta. Es la única puerta de
 * los ajustes de la persona: los de la organización están en Equipo.
 *
 * El formulario de «Qué busco» vive aquí y no en su vista: cambiar de pestaña no
 * lo pierde, y «Guardar» sigue a la vista desde cualquiera. En Avisos y en Mi
 * cuenta cada cosa se guarda en su sitio.
 *
 * El esqueleto va **dentro** de `SpaceShell` y es el mismo que pinta el
 * `loading.tsx` de la ruta: con él fuera, la cabecera del espacio aparecía, se
 * iba mientras llegaba el perfil y volvía.
 */

import { useState } from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { AvisoCambiosSinGuardar } from "@/components/aviso-cambios-sin-guardar";
import { PanelError } from "@/components/console/panel";
import { Recuadro } from "@/components/layout/banda";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { Button } from "@/components/ui/button";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { VISTAS_FUSIONADAS } from "@/lib/space-views";
import { PrimeraVez } from "./_components/primera-vez";
import { QueBuscoView } from "./_components/que-busco/que-busco-view";
import { cuerpoDePerfil, type Perfil, usePerfilScoring } from "./_hooks/use-perfil-scoring";
import { useVistaPrevia } from "./_hooks/use-vista-previa";

const SPACE = CONSOLE_SPACES.find((space) => space.key === "mi-perfil")!;
/** Las vistas que tuvo Ajustes y ahora son un sitio dentro de otra. */
const FUSIONADAS = new Map((VISTAS_FUSIONADAS["mi-perfil"] ?? []).map((vista) => [vista.key, vista]));

const AvisosView = dynamic(() => import("./_components/avisos/avisos-view"), {
  loading: () => <VistaMarcoEsqueleto />,
});
const CuentaView = dynamic(() => import("./_components/cuenta/cuenta-view"), {
  loading: () => <VistaMarcoEsqueleto />,
});

function QueBusco({ perfil, enBlanco, onEnBlanco }: { perfil: Perfil; enBlanco: boolean; onEnBlanco: () => void }) {
  const { data } = perfil;
  // Manda lo guardado y no lo que hay en pantalla: escribir la primera palabra no cambia de vista.
  const primeraVez = !enBlanco && !perfil.hasProfile && !perfil.inherited;
  const previa = useVistaPrevia(cuerpoDePerfil(perfil.valores, perfil.organizationId), {
    enabled: data !== undefined && perfil.weightsValid && !primeraVez,
  });

  if (perfil.isLoading) return <VistaMarcoEsqueleto />;
  if (perfil.errorDeCarga && data === undefined) {
    return (
      <div className="h-full overflow-y-auto">
        <Recuadro>
          <PanelError
            variant="inline"
            title="No se pudo cargar tu perfil"
            error={perfil.errorDeCarga}
            onRetry={perfil.reintentarCarga}
          />
        </Recuadro>
      </div>
    );
  }
  if (primeraVez) return <PrimeraVez perfil={perfil} onEnBlanco={onEnBlanco} />;
  return <QueBuscoView perfil={perfil} previa={previa} />;
}

function Acciones({ perfil }: { perfil: Perfil }) {
  const guardando = perfil.saveMut.isPending;
  return (
    <>
      {perfil.motivoBloqueo && (
        <p role="status" className="text-tf-meta max-w-80 text-pretty">
          {perfil.motivoBloqueo}
        </p>
      )}
      <Button variant="ghost" disabled={guardando} onClick={perfil.descartar}>
        Descartar
      </Button>
      <Button disabled={guardando || perfil.motivoBloqueo !== null} onClick={perfil.guardar}>
        {guardando ? "Guardando…" : "Guardar"}
      </Button>
    </>
  );
}

export default function MiPerfilPage() {
  const perfil = usePerfilScoring();
  // Aquí por lo mismo que el formulario: al volver de otra pestaña se sigue donde se estaba.
  const [enBlanco, setEnBlanco] = useState(false);
  const { view, setView } = useSpaceView(SPACE);
  const fusionada = FUSIONADAS.get(useSearchParams().get("vista") ?? "");
  const vista = fusionada?.en ?? view;

  return (
    <SpaceShell
      spaceKey="mi-perfil"
      view={vista}
      onViewChange={setView}
      actions={perfil.dirty && <Acciones perfil={perfil} />}
      marco
    >
      <AvisoCambiosSinGuardar activo={perfil.dirty} />
      {vista === "que-busco" && <QueBusco perfil={perfil} enBlanco={enBlanco} onEnBlanco={() => setEnBlanco(true)} />}
      {vista === "avisos" && <AvisosView />}
      {vista === "cuenta" && <CuentaView ancla={fusionada?.ancla} />}
    </SpaceShell>
  );
}
