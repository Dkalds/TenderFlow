"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { VISTAS_FUSIONADAS } from "@/lib/space-views";

/**
 * Mercado — siete rutas de mercado como cortes de una sola superficie.
 *
 * `/tendencias`, `/tendencias-cpv`, `/calendario`, `/geografia`, `/tecnologias`
 * y `/organos` eran el mismo dataset mirado de seis maneras, cada una en su
 * página y con su propio menú. Aquí son vistas de un espacio: **el ámbito
 * sobrevive al cambio de corte**, porque cambiar de vista no navega, sólo
 * cambia qué se pinta. Clusters y Proyectos y módulos se retiraron el
 * 2026-12-28 y sus enlaces abren Tecnologías (`VISTAS_FUSIONADAS`).
 *
 * La séptima, **Renovaciones** (`/renovaciones`), llegó con la reestructura
 * 2026-09-20 («un espacio, una pregunta»): era el «Horizonte» de Mi Pipeline y
 * su pregunta —qué contratos ajenos vencen y quién los defiende— es de
 * mercado, no un compromiso personal. Su ruta heredada redirige aquí y el
 * `?vista=horizonte` viejo lo reenvía la página de `/mi-pipeline`.
 *
 * Se cargan bajo demanda (`next/dynamic`): siete pantallas en un solo bundle
 * costarían el arranque del espacio entero para ver un corte.
 *
 * Las vistas viven en `_components/<x>-view.tsx` y las monta una sola entrada,
 * este espacio. Hasta 2026-08 este módulo importaba directamente los `page.tsx`
 * de las rutas heredadas, así que cada uno era a la vez boundary de ruta y
 * componente y Next no podía tratarlo como lo primero.
 */

// El mismo esqueleto que pinta `loading.tsx` de la ruta: la vista aparece donde
// estaba, sin un segundo salto al llegar su chunk.
const loading = () => <VistaEsqueleto />;

const VIEWS: Record<string, React.ComponentType<{ ancla?: string }>> = {
  tiempo: dynamic(() => import("./_components/tendencias-view"), { loading }),
  cpv: dynamic(() => import("./_components/tendencias-cpv-view"), { loading }),
  calendario: dynamic(() => import("./_components/calendario-view"), { loading }),
  geografia: dynamic(() => import("./_components/geografia-view"), { loading }),
  tecnologias: dynamic(() => import("./_components/tecnologias-view"), { loading }),
  organos: dynamic(() => import("./_components/organos-view"), { loading }),
  renovaciones: dynamic(() => import("./_components/renovaciones-view"), { loading }),
};

const SPACE = CONSOLE_SPACES.find((space) => space.key === "mercado")!;

const FUSIONADAS = new Map((VISTAS_FUSIONADAS.mercado ?? []).map((vista) => [vista.key, vista]));

/*
 * Sin «Exportar» propio en la cabecera: el «Exportar ámbito» de la barra de
 * ámbito descarga lo mismo (mismo endpoint, mismos filtros), y cada vista que
 * exporta un corte concreto lo nombra («Exportar órganos», «Exportar
 * tecnologías»…).
 */
export default function MercadoPage() {
  const params = useSearchParams();
  const { view, setView } = useSpaceView(SPACE);

  // `?vista=clusters` y `?vista=proyectos` de antes: se abre Tecnologías.
  const fusionada = FUSIONADAS.get(params.get("vista") ?? "");
  const effective = fusionada?.en ?? view;
  const View = VIEWS[effective] ?? VIEWS.tiempo;

  return (
    <SpaceShell spaceKey="mercado" view={effective} onViewChange={setView}>
      <View ancla={fusionada?.ancla} />
    </SpaceShell>
  );
}
