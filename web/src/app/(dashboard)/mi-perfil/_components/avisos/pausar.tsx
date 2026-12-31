"use client";

/** La pausa —con quién recibe los plazos mientras dura— y las alertas que ha creado la persona. */

import { EnlaceIr, Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { iniciales } from "@/components/pursuits/pursuit-presenters";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useMiembrosActivos } from "@/hooks/use-miembros-activos";
import { useSession } from "@/lib/auth";
import { diaISO, diaISOEnDias, formatDia } from "@/lib/utils";
import { useReglasDeLaOrganizacion } from "../../../mi-watchlist/_hooks/use-reglas-de-la-organizacion";
import { nombreDeRegla } from "../../../mi-watchlist/_hooks/use-watchlist-rules";
import type { Frequency } from "../../../mi-watchlist/_hooks/watchlist-rule-types";
import { useAlternarAlerta } from "../../_hooks/use-avisos-perfil";
import { DIA_Y_MES, type Entrega, PAUSAS, textoDePausa } from "../../_lib/avisos";
import { Fila, LISTA_FILAS } from "../cuenta/fila";
import { claseChip, Opciones } from "./opciones";

/** Los plazos se quedan en quien pausa si no elige a nadie. */
const YO = "yo";

/** El equipo sin la persona: a quién se le pueden pasar los plazos. */
export function useCompaneros() {
  const yo = String(useSession().user?.user_id);
  return useMiembrosActivos().filter(({ id }) => id !== yo);
}

export function Pausar({ entrega, onGuardar }: { entrega: Entrega; onGuardar: (cambios: Partial<Entrega>) => void }) {
  const companeros = useCompaneros();
  const hasta = entrega.pausa_hasta ?? null;
  const pausas: { valor: string; texto: string }[] = PAUSAS.map(({ dias, texto }) => ({
    valor: dias ? diaISOEnDias(dias) : "",
    texto,
  }));
  // Una pausa de una semana, al día siguiente, ya no es ninguna de las cuatro.
  if (hasta && !pausas.some(({ valor }) => valor === hasta)) {
    pausas.push({ valor: hasta, texto: `Hasta el ${formatDia(hasta, DIA_Y_MES)}` });
  }

  return (
    <Panel>
      <PanelTitle as="h2" title="Pausar" />
      <Opciones
        etiqueta="Pausar los avisos"
        valor={hasta ?? ""}
        onElegir={(dia) => onGuardar({ pausa_hasta: dia || null, relevo_user_id: dia ? entrega.relevo_user_id : null })}
        opciones={pausas}
        className="flex flex-wrap gap-2"
        claseOpcion={claseChip}
      />
      {hasta && (
        <div className="mt-4">
          <h3 className="text-tf-body font-semibold">
            Los plazos no se pausan. {companeros.length > 0 ? "¿A quién le llegan?" : "Te siguen llegando."}
          </h3>
          {companeros.length > 0 && (
            <Opciones
              etiqueta="Quién recibe tus plazos"
              valor={entrega.relevo_user_id == null ? YO : String(entrega.relevo_user_id)}
              onElegir={(quien) => onGuardar({ relevo_user_id: quien === YO ? null : Number(quien) })}
              opciones={[{ id: YO, nombre: "Tú" }, ...companeros].map(({ id, nombre }) => ({
                valor: id,
                texto: nombre,
                antes: (
                  <span
                    aria-hidden="true"
                    className="bg-accent text-accent-foreground text-tf-meta mr-2 -ml-1.5 grid size-7 flex-none place-items-center rounded-full font-semibold"
                  >
                    {iniciales(nombre)}
                  </span>
                ),
              }))}
              className="mt-2 flex flex-wrap gap-2"
              claseOpcion={claseChip}
            />
          )}
        </div>
      )}
      <p className="text-tf-body text-muted-foreground mt-3 text-pretty">{textoDePausa(diaISO(), hasta)}</p>
    </Panel>
  );
}

const CUANDO: Record<Frequency, string> = {
  immediate: "Al momento",
  daily: "En el resumen",
  weekly: "Una vez a la semana",
};

/** Cuántas se enseñan; las demás, en Mi Watchlist. */
const ALERTAS_A_LA_VISTA = 6;

export function TusAlertas() {
  const { reglas, items } = useReglasDeLaOrganizacion();
  const alternar = useAlternarAlerta();
  const propias = (items ?? []).filter((r) => r.visibility !== "organization" || r.equipo?.propia);
  const cambiando = alternar.isPending ? alternar.variables : null;

  return (
    <Panel>
      <PanelTitle as="h2" title="Alertas que has creado" />
      {reglas.error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar tus alertas"
          error={reglas.error}
          onRetry={() => void reglas.refetch()}
        />
      ) : reglas.isPending ? (
        <Skeleton className="h-24 w-full" />
      ) : propias.length === 0 ? (
        <p className="text-tf-body text-muted-foreground text-pretty">
          Ninguna todavía. Sirven para seguir algo que tu perfil no cubre: un órgano, una provincia o un importe.
        </p>
      ) : (
        <ul className={LISTA_FILAS}>
          {propias.slice(0, ALERTAS_A_LA_VISTA).map((regla) => {
            const nombre = nombreDeRegla(regla) ?? "Alerta sin nombre";
            const activa = cambiando?.id === regla.id ? cambiando.activa : regla.active;
            return (
              <Fila
                key={regla.id}
                titulo={nombre}
                detalle={activa ? CUANDO[regla.frequency] : "Apagada"}
                accion={
                  <Switch
                    aria-label={nombre}
                    checked={activa}
                    onCheckedChange={(si) => alternar.mutate({ id: regla.id, activa: si })}
                  />
                }
              />
            );
          })}
        </ul>
      )}
      <div className="mt-3">
        <EnlaceIr href="/mi-watchlist">
          {propias.length > ALERTAS_A_LA_VISTA
            ? `Ver las ${propias.length} en Mi Watchlist`
            : propias.length > 0
              ? "Editarlas en Mi Watchlist"
              : "Crear una en Mi Watchlist"}
        </EnlaceIr>
      </div>
    </Panel>
  );
}
