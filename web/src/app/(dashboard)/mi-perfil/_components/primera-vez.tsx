"use client";

/**
 * La primera vez: tu empresa y lo que ha ganado proponen el perfil.
 *
 * Nada se guarda hasta «Usar este perfil»: lo que se marca se ve en el mar con
 * la misma vista previa que «Qué busco».
 */

import { useState, type ReactNode } from "react";
import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAmbitoEquipo } from "@/hooks/use-ambito-equipo";
import type { Schemas } from "@/lib/api-types";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { cuerpoDePerfil, type Perfil, type PerfilValores } from "../_hooks/use-perfil-scoring";
import { useEmpresas, usePropuesta } from "../_hooks/use-propuesta";
import { useVistaPrevia } from "../_hooks/use-vista-previa";
import { BuscadorDeBanda } from "./buscador-de-banda";
import { Mar, RangoDeImporte } from "./que-busco/mar";

type Propuesta = Schemas["PropuestaDePerfil"];
type Marcas = Pick<PerfilValores, "afinidad_keywords" | "cpvs" | "ccaa" | "importe_min" | "importe_max">;

const SIN_MARCAR: Marcas = { afinidad_keywords: [], cpvs: [], ccaa: [], importe_min: null, importe_max: null };

function marcasDe({ palabras, cpvs, comunidades, importe_min, importe_max }: Propuesta): Marcas {
  return {
    afinidad_keywords: palabras.filter((p) => p.marcada).map((p) => p.termino),
    cpvs: cpvs.filter((c) => c.marcada).map((c) => c.codigo),
    ccaa: comunidades.filter((c) => c.marcada).map((c) => c.ccaa),
    importe_min,
    importe_max,
  };
}

const contratos = (n: number) => (n === 1 ? "tu contrato" : `tus ${formatNumber(n)} contratos`);

function detalleDe({ importe_adjudicado, organismos, desde }: Propuesta): string {
  const con = `con ${organismos === 1 ? "1 organismo" : `${formatNumber(organismos)} organismos`}`;
  return `${formatCompactCurrency(importe_adjudicado)} ${con}${desde ? ` desde ${desde}` : ""}. Deja marcado lo que quieras seguir haciendo.`;
}

/** Lo que se marca de una lista, con los contratos que lo respaldan. */
function Casillas({
  titulo,
  explicacion,
  opciones,
  marcadas,
  onCambio,
}: {
  titulo: string;
  explicacion: string;
  opciones: readonly { valor: string; texto: string; contratos: number }[];
  marcadas: readonly string[];
  onCambio: (marcadas: string[]) => void;
}) {
  if (opciones.length === 0) return null;
  return (
    <Panel className="min-w-0">
      <PanelTitle as="h2" title={titulo} className="mb-0" />
      <p className="text-tf-meta text-muted-foreground mt-0.5">{explicacion}</p>
      <ul aria-label={titulo} className="mt-3 flex flex-wrap gap-1.5">
        {opciones.map(({ valor, texto, contratos }) => {
          const marcada = marcadas.includes(valor);
          return (
            <li key={valor} className="max-w-full">
              <label
                className={cn(
                  "text-tf-body has-focus-visible:ring-ring relative flex min-h-9 cursor-pointer items-center gap-2 rounded-md border px-2.5 transition-colors has-focus-visible:ring-1",
                  marcada
                    ? "border-primary-line bg-primary-selected font-medium"
                    : "border-border text-muted-foreground hover:text-foreground",
                )}
              >
                <input
                  type="checkbox"
                  aria-label={`${texto} ${formatNumber(contratos)} ${contratos === 1 ? "contrato" : "contratos"}`}
                  checked={marcada}
                  onChange={() => onCambio(marcada ? marcadas.filter((m) => m !== valor) : [...marcadas, valor])}
                  className="accent-primary h-4 w-4 flex-none outline-none"
                />
                <span className="min-w-0 truncate">{texto}</span>
                <span className="tf-tnum font-semibold">{formatNumber(contratos)}</span>
              </label>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

export function PrimeraVez({ perfil, onEnBlanco }: { perfil: Perfil; onEnBlanco: () => void }) {
  const [texto, setTexto] = useState("");
  const [empresaId, setEmpresaId] = useState<number | null>(null);
  // Lo marcado a mano; hasta que se toca algo manda la propuesta.
  const [tocadas, setTocadas] = useState<Marcas | null>(null);
  const empresas = useEmpresas(texto);
  const { data: propuesta, error, refetch, isLoading } = usePropuesta(empresaId);
  const ambito = useAmbitoEquipo();

  const conContratos = propuesta && propuesta.contratos > 0 ? propuesta : null;
  const marcas = tocadas ?? (conContratos ? marcasDe(conContratos) : SIN_MARCAR);
  const cambiar = (cambios: Partial<Marcas>) => setTocadas({ ...marcas, ...cambios });
  const vistaPrevia = useVistaPrevia(cuerpoDePerfil({ ...perfil.valores, ...marcas }, perfil.organizationId), {
    enabled: true,
  });
  const previa = vistaPrevia.data;

  const guardando = perfil.saveMut.isPending;
  const enBlanco: ReactNode = (
    <Button variant="outline" onClick={onEnBlanco} disabled={guardando}>
      Empezar en blanco
    </Button>
  );

  return (
    <div className="h-full overflow-y-auto">
      <div className={MARCO}>
        <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-4 px-4 pt-5 pb-6 md:px-7">
          <div className="min-w-0 flex-[1_1_20rem]">
            {conContratos && previa ? (
              <FraseBanda
                primera={`Hoy hay ${formatNumber(previa.para_ti)} para ti.`}
                segunda={`Lo ${conContratos.contratos === 1 ? "dice" : "dicen"} ${contratos(conContratos.contratos)}.`}
              />
            ) : (
              <FraseBanda
                primera="¿A qué te dedicas?"
                segunda={
                  previa
                    ? `Hoy hay ${formatNumber(previa.total_scored)} por revisar${ambito ? " en el ámbito de tu equipo" : ""}.`
                    : null
                }
              />
            )}
            <p className="text-tf-body text-rail-foreground mt-3 max-w-[66ch] text-pretty">
              {conContratos ? detalleDe(conContratos) : "Con el nombre de tu empresa basta para empezar."}
            </p>
          </div>
          <BuscadorDeBanda
            id="mp-empresa"
            etiqueta="Tu empresa o su NIF"
            placeholder="Nombre o NIF"
            texto={texto}
            onTexto={setTexto}
            abierto={texto.trim().length > 1 && empresas.buscado.length > 1}
            error={empresas.error}
            vacio="Ninguna empresa con ese nombre ha ganado contratos públicos."
            resultados={empresas.data?.items.map((e) => ({
              id: String(e.empresa_id),
              titulo: e.nombre_canonico,
              detalle: [
                e.nif_canonico,
                `${formatNumber(e.n_adjudicaciones)} ${e.n_adjudicaciones === 1 ? "contrato" : "contratos"}`,
              ]
                .filter(Boolean)
                .join(" · "),
            }))}
            onElegir={(id) => {
              setTexto("");
              setTocadas(null);
              setEmpresaId(Number(id));
            }}
          />
        </div>
        <Mar previa={previa} rango={marcas} />
        <div className="px-4 pt-1 pb-8 md:px-7">
          <RangoDeImporte rango={marcas} onCambio={cambiar} />
        </div>
      </div>

      <div className="space-y-3 px-4 py-4 md:px-6">
        {vistaPrevia.error && (
          <Panel>
            <PanelError
              variant="inline"
              title="No se pudo calcular qué es para ti"
              error={vistaPrevia.error}
              onRetry={vistaPrevia.refetch}
            />
          </Panel>
        )}
        {error ? (
          <Panel>
            <PanelError
              variant="inline"
              title="No se pudieron leer los contratos de tu empresa"
              error={error}
              onRetry={() => void refetch()}
              action={enBlanco}
            />
          </Panel>
        ) : isLoading ? (
          <div aria-busy="true" className="grid gap-3 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-44 w-full rounded-xl" />
            ))}
          </div>
        ) : conContratos ? (
          <>
            <div className="grid items-start gap-3 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1.15fr)_minmax(0,1fr)]">
              <Casillas
                titulo="Lo que has ganado"
                explicacion="Contratos que llevan cada palabra"
                opciones={conContratos.palabras.map((p) => ({
                  valor: p.termino,
                  texto: p.termino,
                  contratos: p.contratos,
                }))}
                marcadas={marcas.afinidad_keywords}
                onCambio={(afinidad_keywords) => cambiar({ afinidad_keywords })}
              />
              <Casillas
                titulo="Con qué códigos"
                explicacion="Contratos por CPV"
                opciones={conContratos.cpvs.map((c) => ({
                  valor: c.codigo,
                  texto: c.nombre ?? `CPV ${c.codigo}`,
                  contratos: c.contratos,
                }))}
                marcadas={marcas.cpvs}
                onCambio={(cpvs) => cambiar({ cpvs })}
              />
              <Casillas
                titulo="Dónde"
                explicacion="Contratos por comunidad"
                opciones={conContratos.comunidades.map((c) => ({
                  valor: c.ccaa,
                  texto: c.ccaa,
                  contratos: c.contratos,
                }))}
                marcadas={marcas.ccaa}
                onCambio={(ccaa) => cambiar({ ccaa })}
              />
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button
                onClick={() => perfil.guardarCon(marcas)}
                disabled={guardando || marcas.afinidad_keywords.length + marcas.cpvs.length === 0}
              >
                {guardando ? "Guardando…" : "Usar este perfil"}
              </Button>
              {enBlanco}
            </div>
          </>
        ) : (
          <Panel>
            <PanelEmpty
              size="pagina"
              title={
                propuesta
                  ? `${propuesta.empresa} no tiene contratos públicos que sirvan de guía`
                  : "Todavía no sabemos a qué te dedicas"
              }
              hint="Busca tu empresa y propondremos un perfil con los contratos públicos que ha ganado. Si no ha ganado ninguno, empieza por una palabra."
              action={enBlanco}
            />
          </Panel>
        )}
      </div>
    </div>
  );
}
