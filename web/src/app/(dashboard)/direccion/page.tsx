"use client";

/**
 * F4.2 — Dirección: si llegas al objetivo, quién va pasado de trabajo y por qué.
 *
 * El embudo vive en Oportunidades → Resultados, por cohorte de altas; Dirección
 * mira los **cierres** de un periodo frente al mismo periodo de hace un año.
 *
 * Tres vistas, en `?vista=` como el resto de espacios:
 * - **Resultado** (`_components/resultado-view.tsx`): el año dibujado y tres
 *   respuestas.
 * - **Equipo** (`_components/carga-equipo.tsx`), con su propia consulta.
 * - **Detalle** (`_components/detalle-view.tsx`): seis preguntas, con el mismo
 *   cuadro que Resultado.
 *
 * La regla de la pantalla: **ninguna cifra se publica por debajo del mínimo**.
 * El backend devuelve `valor: null` con su `n`, y aquí se dice cuántos cierres
 * faltan. Una tasa de éxito del 100 % sobre dos cierres, en la pantalla que mira
 * dirección, es peor que un hueco: el hueco se pregunta, el número se cree.
 */
import dynamic from "next/dynamic";

import { PanelError } from "@/components/console/panel";
import { PeriodoSelector } from "@/components/console/periodo-selector";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { Skeleton } from "@/components/ui/skeleton";
import { useActiveOrganizationId, useRolActivo } from "@/hooks/use-organization";
import { ApiError } from "@/lib/api-client";
import { CONSOLE_SPACES, ROLES_GESTION } from "@/lib/console-spaces";
import { DireccionEsqueleto } from "./_components/direccion-esqueleto";
import { ResultadoView } from "./_components/resultado-view";
import { SinPermisoDireccion } from "./_components/sin-permiso";
import { useCuadroDireccion } from "./_hooks/use-cuadro-direccion";
import { sinOportunidades } from "./_lib/sin-oportunidades";

// Solo Resultado se ve al entrar: la ruta tiene un techo de First Load JS
// (`web/bundle-budget.json`).
const loading = () => <Skeleton className="h-80 w-full rounded-xl" />;
const CargaEquipoView = dynamic(() => import("./_components/carga-equipo").then((modulo) => modulo.CargaEquipoView), {
  loading,
});
const DetalleView = dynamic(() => import("./_components/detalle-view").then((modulo) => modulo.DetalleView), {
  loading,
});

const SPACE = CONSOLE_SPACES.find((space) => space.key === "direccion")!;
const SIN_PESTANAS: [] = [];

export default function DireccionPage() {
  const { view: vista, setView: setVista } = useSpaceView(SPACE);
  // Sin `organization_id` el backend resuelve la organización **personal**, y
  // las oportunidades viven en la del equipo: cada vista la manda.
  const organizationId = useActiveOrganizationId();
  // Con el rol ya conocido, un `member` no lanza consultas que van a dar 403:
  // ve el aviso en las tres vistas. Mientras no se sabe, las vistas piden y el
  // 403 del backend dice lo mismo. Los roles son los mismos con los que el rail
  // decide si enseña el espacio (`ROLES_GESTION`).
  const rol = useRolActivo();
  const sinPermiso = rol !== undefined && !ROLES_GESTION.has(rol);
  const enEquipo = vista === "carga";
  const cuadro = useCuadroDireccion(organizationId, !sinPermiso && !enEquipo);
  // 403 es «tu rol no llega»; cualquier otro fallo es un fallo. Enseñarlo todo
  // como problema de permisos mandaba a un propietario a pelearse con un rol
  // correcto mientras la API estaba caída, y hacía invisible la caída.
  const prohibido = cuadro.error instanceof ApiError && cuadro.error.status === 403;

  const cuerpo = () => {
    if (sinPermiso || (!enEquipo && prohibido)) return <SinPermisoDireccion />;
    if (enEquipo) return <CargaEquipoView organizationId={organizationId} />;
    if (cuadro.isError) {
      return (
        <PanelError
          title="No se ha podido cargar Dirección"
          error={cuadro.error}
          onRetry={() => void cuadro.refetch()}
        />
      );
    }
    if (cuadro.isPending) return vista === "detalle" ? loading() : <DireccionEsqueleto />;
    if (vista === "detalle") return <DetalleView cuadro={cuadro.data} actualizando={cuadro.isPlaceholderData} />;
    return (
      <ResultadoView
        cuadro={cuadro.data}
        periodo={cuadro.periodo}
        onPeriodo={cuadro.cambiarPeriodo}
        actualizando={cuadro.isPlaceholderData}
      />
    );
  };
  // En Detalle manda sobre las seis capas; en Resultado, solo sobre la hoja, y va en ella.
  const conPeriodo = vista === "detalle" && cuadro.data && !sinOportunidades(cuadro.data);

  return (
    <SpaceShell
      spaceKey="direccion"
      // Sin permiso las tres vistas dicen lo mismo: no se ofrecen.
      pestanas={sinPermiso || prohibido ? SIN_PESTANAS : undefined}
      view={vista}
      onViewChange={setVista}
      // A ras de la montaña: sin ella (error, permisos) la cabecera es la de siempre.
      pino={vista === "resultado" && !sinPermiso && !cuadro.isError}
      actions={conPeriodo ? <PeriodoSelector periodo={cuadro.periodo} onChange={cuadro.cambiarPeriodo} /> : undefined}
    >
      {cuerpo()}
    </SpaceShell>
  );
}
