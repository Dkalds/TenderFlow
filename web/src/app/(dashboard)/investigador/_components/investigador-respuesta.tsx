"use client";

/**
 * La respuesta a una pregunta: contratos, un ranking o una cifra.
 *
 * Lo comprobado y lo dudoso no se mezclan nunca, y lo que la respuesta no cubre
 * se dice con su número.
 */

import { Download } from "lucide-react";
import type { ReactNode } from "react";
import { Aviso, PanelEmpty, PanelError, Segmented } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { toast } from "@/lib/toast";
import { cn, formatNumber } from "@/lib/utils";
import type { ExpedienteMarcado } from "../_hooks/use-asistente";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import type { Respuesta } from "../_hooks/use-preguntas";
import { acotaBaja, DUDA, textoAviso, tituloListado, type Contrato, type Ficha } from "../_lib/ficha";
import { ContratoEncontrado } from "./contrato-encontrado";
import { Cifras, Ranking } from "./investigador-cuentas";
import { InvestigadorSkeleton } from "./investigador-feedback";
import { ID_TITULAR, Titular, Vacio } from "./respuesta-comun";

const ORDENES = [
  { value: "recientes", label: "Más recientes" },
  { value: "importe", label: "Mayor importe" },
  { value: "baja", label: "Mayor baja" },
  { value: "plazo", label: "Cierran antes" },
  { value: "vencimiento", label: "Vencen antes" },
] as const satisfies readonly { value: NonNullable<Ficha["orden"]>; label: string }[];

interface Marcado {
  seleccion: ExpedienteMarcado[];
  seleccionLlena: boolean;
  onAlternar: (contrato: Contrato) => void;
}

interface Props extends Marcado {
  preguntas: PreguntasInvestigador;
}

function ComoPalabras({ onClick }: { onClick: () => void }) {
  return (
    <Button type="button" variant="outline" size="sm" onClick={onClick}>
      Buscar como palabras
    </Button>
  );
}

/** Lo que oye un lector de pantalla. El fallo lo anuncia su propio panel. */
function anuncio({ respuesta, ficha, error, leyendo }: PreguntasInvestigador): string {
  if (!respuesta) return error != null ? "" : leyendo ? "Leyendo la pregunta" : "Buscando contratos";
  if (respuesta.salida === "sin_datos") return "Respuesta: eso no se publica";
  if (respuesta.salida === "no_cubierto") return "Respuesta: todavía no se puede filtrar por eso";
  if (((respuesta.ficha ?? ficha)?.salida ?? "listado") !== "listado") return "Respuesta lista";
  return `Respuesta: ${tituloListado(respuesta.total, respuesta.total_dudosos)}`;
}

export function InvestigadorRespuesta(props: Props) {
  return (
    <>
      {/* La región no se desmonta entre la espera y la respuesta: si naciera con su texto, no se oiría. */}
      <p role="status" className="sr-only">
        {anuncio(props.preguntas)}
      </p>
      <Cuerpo {...props} />
    </>
  );
}

function Cuerpo({ preguntas, ...marcado }: Props) {
  const { respuesta, error, cargando, leyendo, comoPalabras, reintentar } = preguntas;
  if (cargando || (!respuesta && error == null)) {
    return (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-tf-body font-medium">{leyendo ? "Leyendo tu pregunta…" : "Buscando…"}</p>
          {leyendo && <ComoPalabras onClick={comoPalabras} />}
        </div>
        {/* Trae su propia región viva, y la espera ya se ha anunciado. */}
        <div aria-hidden="true">
          <InvestigadorSkeleton />
        </div>
      </div>
    );
  }
  if (!respuesta) {
    return (
      <div className="space-y-3">
        <PanelError title="No se pudo responder a tu pregunta" error={error} onRetry={reintentar} />
        <div className="flex justify-center">
          <ComoPalabras onClick={comoPalabras} />
        </div>
      </div>
    );
  }
  if (respuesta.salida === "sin_datos") {
    return <PanelEmpty title="Eso no se publica" hint={respuesta.motivo} />;
  }
  if (respuesta.salida === "no_cubierto") {
    return (
      <PanelEmpty
        title="Todavía no sé filtrar por eso"
        hint={respuesta.motivo}
        action={<ComoPalabras onClick={comoPalabras} />}
      />
    );
  }
  return <Resultado preguntas={preguntas} respuesta={respuesta} {...marcado} />;
}

function Resultado({ preguntas, respuesta, ...marcado }: Props & { respuesta: Respuesta }) {
  const { actualizando, corregir, error, reintentar } = preguntas;
  // La ficha que dio lo que se ve: al corregir, la de la pantalla ya es la siguiente.
  const ficha: Ficha = respuesta.ficha ?? preguntas.ficha ?? {};
  const { salida = "listado" } = ficha;
  const sinResolver = respuesta.sin_resolver ?? [];
  const avisos = respuesta.avisos ?? [];

  return (
    <section
      aria-labelledby={ID_TITULAR}
      aria-busy={actualizando}
      className={cn("min-w-0 space-y-3 transition-opacity", actualizando && "opacity-60")}
    >
      {sinResolver.length > 0 && (
        <Aviso tone="warning">
          {sinResolver.map((n) => `«${n}»`).join(", ")} no {sinResolver.length === 1 ? "aparece" : "aparecen"} en ningún
          contrato.
        </Aviso>
      )}
      {salida === "listado" ? (
        <Listado preguntas={preguntas} respuesta={respuesta} {...marcado} />
      ) : salida === "ranking_empresas" || salida === "ranking_organos" ? (
        <Ranking ficha={ficha} filas={respuesta.ranking ?? []} corregir={corregir} />
      ) : (
        <Cifras ficha={ficha} salida={salida} cifras={respuesta.cifras ?? []} avisos={avisos} corregir={corregir} />
      )}
      {error != null && (
        <div role="alert">
          <Aviso
            tone="warning"
            action={
              <Button type="button" variant="ghost" size="sm" onClick={reintentar}>
                Reintentar
              </Button>
            }
          >
            La última petición ha fallado. Lo que ves es la respuesta anterior.
          </Aviso>
        </div>
      )}
      {avisos.length > 0 && (
        <ul className="text-tf-meta text-muted-foreground space-y-1">
          {avisos.map((aviso) => (
            <li key={aviso.tipo}>{textoAviso(aviso, salida)}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** El CSV se compone al pedirlo: su código no viaja con la primera carga. */
async function exportar(contratos: Contrato[]) {
  try {
    const { exportarContratos } = await import("../_lib/export-csv");
    exportarContratos(contratos);
  } catch {
    toast.error("No se pudo exportar. Vuelve a intentarlo.");
  }
}

function Listado({ preguntas, respuesta, ...marcado }: Props & { respuesta: Respuesta }) {
  const { contratos, ficha, corregir, mostrarMas, cargandoMas } = preguntas;
  const dudosos = respuesta.dudosos ?? [];
  const cercanos = respuesta.cercanos ?? [];
  const { total, total_dudosos: totalDudosos } = respuesta;
  const enPantalla = [...contratos, ...dudosos];
  const orden = ficha?.orden ?? "recientes";

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Titular>{tituloListado(total, totalDudosos)}</Titular>
        {enPantalla.length > 0 && (
          <Button variant="outline" size="sm" onClick={() => void exportar(enPantalla)}>
            <Download aria-hidden="true" />
            Exportar CSV
          </Button>
        )}
      </div>
      {(total > 1 || orden !== "recientes") && (
        <Segmented
          aria-label="Ordenar por"
          // Ordenar por la baja aparta los contratos con una dudosa: solo si ya se pregunta por ella.
          options={ORDENES.filter((o) => o.value !== "baja" || orden === "baja" || acotaBaja(ficha ?? {}))}
          value={orden}
          onChange={(nuevo) => corregir({ ...ficha, orden: nuevo })}
        />
      )}
      <Tarjetas contratos={contratos} nivel="h3" {...marcado} />
      {mostrarMas && (
        <div className="flex justify-center">
          <Button variant="outline" size="sm" onClick={mostrarMas} disabled={cargandoMas} aria-busy={cargandoMas}>
            {cargandoMas ? "Cargando…" : "Mostrar más"}
          </Button>
        </div>
      )}
      {dudosos.length > 0 && <Dudosos dudosos={dudosos} total={totalDudosos} {...marcado} />}
      {total === 0 && cercanos.length > 0 && (
        <div className="space-y-3">
          <Subtitulo titulo="Los más cercanos">
            Se salen de un límite de los que pides, y son los que menos se alejan.
          </Subtitulo>
          <Tarjetas contratos={cercanos} nivel="h4" {...marcado} />
        </div>
      )}
      {enPantalla.length === 0 && cercanos.length === 0 && <Vacio />}
    </>
  );
}

function Subtitulo({ titulo, children }: { titulo: string; children?: ReactNode }) {
  return (
    <div className="pt-2">
      <h3 className="text-tf-lede font-semibold">{titulo}</h3>
      {children && <p className="text-tf-meta text-muted-foreground mt-0.5">{children}</p>}
    </div>
  );
}

function Dudosos({ dudosos, total, ...marcado }: { dudosos: Contrato[]; total: number } & Marcado) {
  // Si todos dudan de lo mismo se dice una vez, no en cada tarjeta.
  const motivos = new Set(dudosos.map((c) => (c.dudas ?? []).map((d) => DUDA[d]).join(". ")));
  const comun = motivos.size === 1 ? [...motivos][0] : null;
  const parte = dudosos.length === 1 ? "Solo el primero." : `Solo los ${dudosos.length} primeros.`;
  return (
    <div className="space-y-3">
      <Subtitulo titulo={total === 1 ? "1 dudoso" : `${formatNumber(total)} dudosos`}>
        {[comun && `${comun}.`, total > dudosos.length && parte].filter(Boolean).join(" ")}
      </Subtitulo>
      <Tarjetas contratos={dudosos} nivel="h4" callarDudas={comun !== null} {...marcado} />
    </div>
  );
}

function Tarjetas({
  contratos,
  seleccion,
  seleccionLlena,
  onAlternar,
  ...tarjeta
}: { contratos: Contrato[]; nivel: "h3" | "h4"; callarDudas?: boolean } & Marcado) {
  const marcados = new Set(seleccion.map((s) => s.id));
  return contratos.map((c) => (
    <ContratoEncontrado
      key={c.id_externo}
      contrato={c}
      marcado={marcados.has(c.id_externo)}
      sinHueco={seleccionLlena && !marcados.has(c.id_externo)}
      onAlternar={onAlternar}
      {...tarjeta}
    />
  ));
}
