"use client";

import * as React from "react";
import { Download } from "lucide-react";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useLeerHistorico, useRefrescarAlCerrar, useRevisarHistorico } from "@/hooks/use-importar-historico";
import { detalleTecnico, getErrorMessage } from "@/lib/query-feedback";
import { cn, formatNumber } from "@/lib/utils";
import { ElegirColumnas, PestanasSinLeer } from "./elegir-columnas";
import { ElegirFichero } from "./elegir-fichero";
import {
  filasParaRevisar,
  nombrarPestanas,
  tablaDeFuera,
  type Columnas,
  type Hoja,
  type Resultado,
  type Revision,
} from "./historico";
import { FilasPorGrupo, PalabrasDelResultado, QueHaCambiado } from "./vista-previa";

const SIN_ELEGIR: ReadonlyMap<number, string> = new Map();
const ofertas = (n: number) => `${formatNumber(n)} ${n === 1 ? "oferta" : "ofertas"}`;

/**
 * CU-59 — Importar las ofertas pasadas desde la hoja de la empresa. Hasta «Importar»
 * no se guarda nada: la API revisa las filas y dice qué pasaría con cada una.
 */
export function DialogoImportarHistorico({ onCerrar }: { onCerrar: () => void }) {
  const leer = useLeerHistorico();
  const revisar = useRevisarHistorico();
  const [hoja, setHoja] = React.useState<Hoja | null>(null);
  const [columnas, setColumnas] = React.useState<Columnas>({});
  const [revision, setRevision] = React.useState<Revision | null>(null);
  const [palabras, setPalabras] = React.useState<Revision["sin_reconocer"]>([]);
  const [resultados, setResultados] = React.useState<Record<string, Resultado>>({});
  const [elegidos, setElegidos] = React.useState(SIN_ELEGIR);
  // Algo ha cambiado desde la última revisión: lo que se ve ya no es lo que se importaría.
  const [porComprobar, setPorComprobar] = React.useState(false);

  useRefrescarAlCerrar(!!revision?.confirmada);

  const paso = revision?.confirmada ? "hecho" : revision ? "revision" : hoja ? "columnas" : "fichero";
  const titulo = React.useRef<HTMLHeadingElement>(null);
  // El botón que trajo hasta aquí ya no está: sin esto, el foco se iría al documento.
  React.useEffect(() => titulo.current?.focus(), [paso]);

  const abrirHoja = async (fichero: File) => {
    try {
      const leida = await leer.mutateAsync(fichero);
      setHoja(leida);
      setColumnas(leida.columnas);
    } catch {
      // Se pinta abajo, con el diálogo abierto.
    }
  };

  const revisarFilas = async ({ desdeCero = false, confirmar = false } = {}) => {
    if (!hoja || revisar.isPending) return;
    const suyos = new Map(desdeCero ? [] : elegidos);
    if (confirmar) {
      // Se importa lo que se ha visto: cada fila, con el expediente de la vista previa.
      for (const { situacion, n, expediente } of revision?.filas ?? [])
        if (situacion === "crear" && expediente) suyos.set(n, expediente.licitacion_id);
    }
    try {
      const nueva = await revisar.mutateAsync({
        filas: filasParaRevisar(hoja, columnas, suyos),
        resultados: desdeCero ? {} : resultados,
        confirmar,
      });
      setRevision(nueva);
      setPorComprobar(false);
      if (desdeCero) {
        // Las palabras se quedan a la vista aunque ya tengan significado: se pueden cambiar.
        setPalabras(nueva.sin_reconocer);
        setResultados({});
        setElegidos(SIN_ELEGIR);
      }
    } catch {
      // Igual que al leer.
    }
  };

  const escrito = React.useMemo(
    () =>
      new Map(
        hoja
          ? filasParaRevisar(hoja, columnas, SIN_ELEGIR).map(
              ({ n, expediente, enlace, organo }) =>
                [n, [expediente || enlace, organo].filter(Boolean).join(" · ")] as const,
            )
          : [],
      ),
    [hoja, columnas],
  );
  const cuantas =
    revision?.filas.filter(({ situacion }) => situacion === "crear" || situacion === "creada").length ?? 0;
  const fuera = hoja && revision ? tablaDeFuera(hoja, revision) : [];
  const error = paso === "fichero" ? leer.error : revisar.error;

  const descargarFuera = async () => {
    const { csvBlob, guardarFichero } = await import("@/lib/export");
    guardarFichero("ofertas-sin-importar.csv", csvBlob(fuera));
  };

  const mensaje = getErrorMessage(error, "accion");
  return (
    // Con la importación en camino ya no hay nada que cancelar.
    <Dialog open onOpenChange={(abierto) => (abierto || revisar.isPending ? undefined : onCerrar())}>
      <DialogContent
        className={cn(
          "flex max-h-[calc(100dvh-2rem)] w-[min(46rem,calc(100vw-2rem))] flex-col gap-4 p-5",
          // Alto fijo: cada grupo de filas mide distinto y el diálogo saltaría al cambiar.
          revision && "h-[46rem]",
        )}
        // Un clic fuera no puede tirar lo que se lleva elegido.
        onInteractOutside={(evento) =>
          paso === "columnas" || paso === "revision" ? evento.preventDefault() : undefined
        }
      >
        <div>
          <DialogTitle ref={titulo} tabIndex={-1} className="focus:outline-none">
            {paso === "hecho"
              ? cuantas === 0
                ? "No se ha importado ninguna oferta"
                : cuantas === 1
                  ? "Se ha importado 1 oferta"
                  : `Se han importado ${ofertas(cuantas)}`
              : paso === "revision"
                ? "Revisa lo que se va a importar"
                : paso === "columnas"
                  ? "¿Qué hay en cada columna?"
                  : "Importar histórico de ofertas"}
          </DialogTitle>
          <DialogDescription className="mt-1" role={revision ? "status" : undefined}>
            {paso === "hecho"
              ? `De las ${formatNumber(revision?.filas.length ?? 0)} filas de la hoja. No se ha avisado a nadie.`
              : revision
                ? cuantas === 0
                  ? `Ninguna de las ${formatNumber(revision.filas.length)} filas se puede importar todavía.`
                  : `De ${formatNumber(revision.filas.length)} filas se ${cuantas === 1 ? "importará" : "importarán"} ${formatNumber(cuantas)}. Todavía no se ha guardado nada.`
                : hoja
                  ? `Hemos leído ${formatNumber(hoja.filas.length)} filas${hoja.pestanas.length > 0 ? ` de ${nombrarPestanas(hoja.pestanas)}` : ""}. Repasa que cada dato salga de su columna.`
                  : "Sube la hoja con las ofertas que tu empresa ya ha presentado. Antes de guardar nada verás qué pasa con cada una."}
          </DialogDescription>
        </div>

        <div className="-mx-1 min-h-0 flex-1 space-y-5 overflow-y-auto px-1 pb-1">
          {!hoja ? (
            <ElegirFichero leyendo={leer.isPending} onFichero={(fichero) => void abrirHoja(fichero)} />
          ) : !revision ? (
            <>
              <PestanasSinLeer pestanas={hoja.pestanas_sin_leer} />
              <ElegirColumnas hoja={hoja} columnas={columnas} onCambiar={setColumnas} />
            </>
          ) : (
            <>
              {revision.confirmada ? (
                <QueHaCambiado filas={revision.filas} />
              ) : palabras.length > 0 ? (
                <PalabrasDelResultado
                  palabras={palabras}
                  resultados={resultados}
                  onCambiar={(texto, resultado) => {
                    const { [texto]: _, ...resto } = resultados;
                    setResultados(resultado ? { ...resto, [texto]: resultado } : resto);
                    setPorComprobar(true);
                  }}
                />
              ) : null}
              <FilasPorGrupo
                revision={revision}
                escrito={escrito}
                elegidos={elegidos}
                onElegir={
                  revision.confirmada
                    ? undefined
                    : (cambios) => {
                        const nuevos = new Map(elegidos);
                        for (const [n, licitacionId] of cambios)
                          if (licitacionId) nuevos.set(n, licitacionId);
                          else nuevos.delete(n);
                        setElegidos(nuevos);
                        setPorComprobar(true);
                      }
                }
              />
            </>
          )}
        </div>

        {error ? (
          <PanelError
            variant="inline"
            title={
              paso === "fichero"
                ? "No se pudo leer la hoja"
                : paso === "columnas" || porComprobar
                  ? "No se pudieron comprobar las ofertas"
                  : "No se pudo terminar la importación"
            }
            // Sin respuesta no se sabe si llegó a guardarse, y repetirla no duplica.
            message={
              paso === "revision" && !porComprobar ? `${mensaje} Puedes repetirla: no se duplica nada.` : mensaje
            }
            detail={detalleTecnico(error, mensaje)}
            className="py-0"
          />
        ) : null}

        {hoja ? (
          <div className="flex flex-wrap items-center justify-end gap-2">
            {paso === "hecho" ? null : (
              <Button
                variant="ghost"
                size="sm"
                disabled={revisar.isPending}
                onClick={() => {
                  revisar.reset();
                  if (revision) setRevision(null);
                  else setHoja(null);
                }}
              >
                {revision ? "Cambiar columnas" : "Elegir otra hoja"}
              </Button>
            )}
            {fuera.length > 1 ? (
              <Button variant="outline" size="sm" onClick={() => void descargarFuera()}>
                <Download aria-hidden="true" />
                <span>
                  <span className="max-sm:sr-only">Descargar</span>{" "}
                  {fuera.length === 2 ? "la que no entra" : `las ${formatNumber(fuera.length - 1)} que no entran`}
                </span>
              </Button>
            ) : null}
            {paso === "hecho" ? (
              <Button size="sm" onClick={onCerrar}>
                Cerrar
              </Button>
            ) : (
              <Button
                size="sm"
                disabled={
                  revision
                    ? !porComprobar && cuantas === 0
                    : columnas.expediente === undefined && columnas.enlace === undefined
                }
                // `aria-disabled` mientras se envía: con `disabled` el foco caería al documento.
                aria-disabled={revisar.isPending || undefined}
                className="aria-disabled:opacity-50 max-sm:w-full"
                onClick={() => void revisarFilas({ desdeCero: !revision, confirmar: !!revision && !porComprobar })}
              >
                {revisar.isPending
                  ? revision && !porComprobar
                    ? "Importando…"
                    : "Comprobando…"
                  : !revision
                    ? "Comprobar las ofertas"
                    : porComprobar
                      ? "Comprobar de nuevo"
                      : cuantas === 0
                        ? "Importar"
                        : `Importar ${ofertas(cuantas)}`}
              </Button>
            )}
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
