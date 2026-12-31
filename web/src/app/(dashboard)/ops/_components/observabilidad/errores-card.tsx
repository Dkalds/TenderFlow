"use client";

/**
 * Lo que falla, agrupado por huella: en la API y en el navegador de los
 * usuarios (`GET /security/client-errors`), en dos listas con su nombre.
 *
 * De la API se guarda la operación y la clase del fallo, nunca su texto: puede
 * llevar un dato de cliente. Del navegador, la ruta y el mensaje; sin IP, sin
 * correo y sin query string.
 *
 * Solo se monta para administradores (la ruta lo exige): quien llama decide, y
 * así la consulta ni sale para quien iba a recibir un 403.
 */

import { Panel, PanelEmpty, PanelError, PanelTitle, SectionTitle } from "@/components/console/panel";
import { TablaDensa } from "@/components/console/tabla-densa";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime, formatNumber } from "@/lib/utils";
import { useErrores, type OrigenDeError } from "../../_hooks/use-observabilidad";

const LIMITE = 20;

/** Qué se lee de cada origen. `referencia` es lo que `build` significa en él. */
const ORIGEN: Record<
  OrigenDeError,
  {
    titulo: string;
    pista: string;
    rotulo: string;
    columnas: [string, string];
    referencia: string;
    fallo: string;
    vacio: string;
  }
> = {
  api: {
    titulo: "En la API",
    pista: "Peticiones que acabaron en un fallo interno",
    rotulo: "Fallos de la API, agrupados",
    columnas: ["Tipo de fallo", "Operación"],
    referencia: "versión",
    fallo: "No se pudieron cargar los errores de la API",
    vacio: "Ningún fallo de la API registrado",
  },
  navegador: {
    titulo: "En el navegador",
    pista: "Fallos de la web que han visto los usuarios",
    rotulo: "Errores del navegador, agrupados",
    columnas: ["Mensaje", "Ruta"],
    // El `digest` que Next pone al error de servidor, con el que se busca en los registros.
    referencia: "referencia en los registros",
    fallo: "No se pudieron cargar los errores del navegador",
    vacio: "Ningún error del navegador registrado",
  },
};

function Errores({ origen }: { origen: OrigenDeError }) {
  const { data, isLoading, error, refetch } = useErrores(origen, LIMITE);
  const { titulo, pista, rotulo, columnas, referencia, fallo, vacio } = ORIGEN[origen];
  const filas = data?.items ?? [];

  return (
    <div>
      <SectionTitle as="h3" hint={pista}>
        {titulo}
      </SectionTitle>
      {isLoading ? (
        <Skeleton className="h-20 w-full" />
      ) : error ? (
        <PanelError variant="inline" title={fallo} error={error} onRetry={() => void refetch()} />
      ) : filas.length === 0 ? (
        <PanelEmpty size="linea" title={vacio} />
      ) : (
        <TablaDensa
          rotulo={rotulo}
          columnas={[...columnas, "Veces", "Última vez"]}
          derecha={["Veces"]}
          className="min-w-[640px] [&_:is(td,th):first-child]:pl-0"
        >
          {filas.map((fila) => (
            <tr key={fila.fingerprint} className="border-divider border-b last:border-0">
              {/* `w-full` con `max-w-0`: la columna se queda todo el ancho que
                  sobra y el mensaje largo se recorta en vez de estirarla. El
                  mínimo, para que una operación larga no la deje en nada. */}
              <td className="w-full max-w-0 min-w-52 px-3 py-2">
                <Pista contenido={fila.mensaje ?? undefined}>
                  <span className="block truncate">{fila.mensaje ?? "sin mensaje"}</span>
                </Pista>
                {/* Desde cuándo: es lo que dice si lo trajo la última entrega
                    o si ya estaba. */}
                <span className="tf-tnum text-tf-meta text-muted-foreground block break-words">
                  {fila.primera_vez ? `Desde el ${formatDateTime(fila.primera_vez)}` : "Sin fecha de inicio"}
                  {fila.build ? (
                    <>
                      {` · ${referencia} `}
                      <span className="font-mono">{fila.build}</span>
                    </>
                  ) : null}
                </span>
              </td>
              <td className="text-tf-meta text-muted-foreground px-3 py-2 font-mono whitespace-nowrap">
                {fila.ruta ?? "—"}
              </td>
              <td className="tf-tnum px-3 py-2 text-right font-medium">{formatNumber(fila.ocurrencias)}</td>
              <td className="tf-tnum text-tf-meta text-muted-foreground px-3 py-2 whitespace-nowrap">
                {fila.ultima_vez ? formatDateTime(fila.ultima_vez) : "—"}
              </td>
            </tr>
          ))}
        </TablaDensa>
      )}
    </div>
  );
}

export function ErroresCard() {
  return (
    <Panel>
      <PanelTitle title="Errores" as="h2" hint="Agrupados por causa, los más recientes primero" />
      <div className="space-y-6">
        <Errores origen="api" />
        <Errores origen="navegador" />
      </div>
    </Panel>
  );
}
