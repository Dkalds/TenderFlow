"use client";

/**
 * La respuesta a una pregunta: contratos, un ranking o una cifra. Su titular y su dibujo siguen en la
 * banda de la caja, y las listas van en el papel.
 *
 * Lo comprobado y lo dudoso no se mezclan nunca, y lo que la respuesta no cubre
 * se dice con su número.
 */

import { Aviso, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import type { Respuesta } from "../_hooks/use-preguntas";
import { textoSinCubrir } from "../_lib/avisos";
import { tituloListado, type Ficha } from "../_lib/ficha";
import { EstadoBanda } from "./estado-banda";
import { InvestigadorSkeleton } from "./investigador-feedback";
import { Cifras } from "./cifras";
import type { Marcado } from "./lista-contratos";
import { Listado } from "./listado";
import { Ranking } from "./ranking";
import { Avisos, ID_TITULAR, Papel } from "./respuesta-comun";
import { EnlaceBanda } from "./sobre-banda";
import { Vencimientos } from "./vencimientos";

interface Props extends Marcado {
  preguntas: PreguntasInvestigador;
}

/** Lo que oye un lector de pantalla. El fallo lo anuncia su propio panel. */
function anuncio({ respuesta, ficha, error, leyendo }: PreguntasInvestigador): string {
  if (!respuesta) return error != null ? "" : leyendo ? "Leyendo la pregunta" : "Buscando contratos";
  if (respuesta.salida === "sin_datos") return "Respuesta: eso no se publica";
  if (respuesta.salida === "no_cubierto") return "Respuesta: todavía no se puede filtrar por eso";
  const leida: Ficha = respuesta.ficha ?? ficha ?? {};
  const dice =
    (leida.salida ?? "listado") === "listado"
      ? `Respuesta: ${tituloListado(respuesta.total, respuesta.total_dudosos)}`
      : "Respuesta lista";
  const sinCubrir = textoSinCubrir(respuesta, leida);
  return sinCubrir ? `${dice}. ${sinCubrir}` : dice;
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
      <>
        <EstadoBanda
          estado={leyendo ? "leyendo" : "buscando"}
          titulo={leyendo ? "Leyendo tu pregunta…" : "Buscando…"}
          acciones={leyendo && <EnlaceBanda onClick={comoPalabras}>Buscar como palabras</EnlaceBanda>}
        />
        {/* Trae su propia región viva, y la espera ya se ha anunciado. */}
        <Papel>
          <div aria-hidden="true">
            <InvestigadorSkeleton />
          </div>
        </Papel>
      </>
    );
  }
  if (!respuesta) {
    return (
      <>
        <EstadoBanda
          estado="fallo"
          titulo="No se pudo responder a tu pregunta"
          detalle={preguntas.ficha && "Los filtros siguen puestos."}
        />
        <Papel>
          <PanelError
            title="La respuesta no ha llegado"
            error={error}
            onRetry={reintentar}
            action={
              <Button type="button" variant="link" size="sm" className="px-0" onClick={comoPalabras}>
                Buscar como palabras
              </Button>
            }
          />
        </Papel>
      </>
    );
  }
  if (respuesta.salida === "sin_datos") {
    return (
      <EstadoBanda
        estado="no_se_publica"
        titulo="Eso no se publica"
        detalle={respuesta.motivo}
        acciones={<EnlaceBanda onClick={comoPalabras}>Buscar como palabras</EnlaceBanda>}
      />
    );
  }
  if (respuesta.salida === "no_cubierto") {
    return (
      <EstadoBanda
        estado="sin_filtro"
        titulo="Todavía no sé filtrar por eso"
        detalle={respuesta.motivo}
        acciones={
          <Button type="button" onClick={comoPalabras}>
            Buscar como palabras
          </Button>
        }
      />
    );
  }
  return <Resultado preguntas={preguntas} respuesta={respuesta} {...marcado} />;
}

function Resultado({ preguntas, respuesta, ...marcado }: Props & { respuesta: Respuesta }) {
  const { actualizando, error, reintentar } = preguntas;
  // La ficha que dio lo que se ve: al corregir, la de la pantalla ya es la siguiente.
  const ficha: Ficha = respuesta.ficha ?? preguntas.ficha ?? {};
  const { salida = "listado" } = ficha;
  const sinResolver = respuesta.sin_resolver ?? [];
  const sinCubrir = textoSinCubrir(respuesta, ficha);

  const arriba = (
    <>
      {sinCubrir && <Aviso tone="warning">{sinCubrir}</Aviso>}
      {sinResolver.length > 0 && (
        <Aviso tone="warning">
          {sinResolver.map((n) => `«${n}»`).join(", ")} no {sinResolver.length === 1 ? "aparece" : "aparecen"} en ningún
          contrato.
        </Aviso>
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
    </>
  );
  const pie = <Avisos avisos={respuesta.avisos} salida={salida} />;
  const comun = { preguntas, respuesta, ficha, vigente: preguntas.ficha ?? ficha, arriba, pie, ...marcado };

  return (
    <section aria-labelledby={ID_TITULAR} aria-busy={actualizando} className="group/respuesta min-w-0">
      {salida === "listado" ? (
        // Lo que vence va en su calendario; lo demás, en la criba.
        ficha.vence_desde || ficha.vence_hasta || ficha.orden === "vencimiento" ? (
          <Vencimientos {...comun} />
        ) : (
          <Listado {...comun} />
        )
      ) : salida === "ranking_empresas" || salida === "ranking_organos" ? (
        <Ranking {...comun} salida={salida} />
      ) : (
        // Lo que se aparta de una suma no vale para otra.
        <Cifras key={JSON.stringify(ficha)} {...comun} salida={salida} />
      )}
    </section>
  );
}
