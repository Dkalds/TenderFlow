"use client";

/** La confirmación: todo lo que se va a guardar, de dónde sale, y una casilla en cada cosa. */
import * as React from "react";
import { PanelError } from "@/components/console/panel";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import type { Schemas } from "@/lib/api-types";
import { cn, formatCurrency, formatDate } from "@/lib/utils";
import type { PrimerDiaEnCurso } from "../../_hooks/use-primer-dia";
import { comunidadesDe, type Marcas, marcasDe, textoAlerta } from "../../_lib/confirmar";
import { contratosEnTexto } from "../../_lib/primer-dia";
import { CasillasTecnologia } from "../casillas-tecnologia";
import { ENLACE } from "../personas/ficha-persona";

const LISTA = new Intl.ListFormat("es");
/** Las que propone el servidor, como mucho (`services/referencias_sugeridas.py`). */
const TOPE_REFERENCIAS = 10;
const DE_CONTRATOS = "De tus contratos";
const REGISTRO_CCN = "https://gobernanza.ccn-cert.cni.es/certificados";

/** El nombre se decide aquí: después no se cambia. Sin `propuesta` no sabemos nada de ella y se escribe. */
export function PasoEmpresa({ dia }: { dia: PrimerDiaEnCurso }) {
  const { propuesta } = dia;
  const [nombre, setNombre] = React.useState(propuesta?.empresa ?? "");
  const [marcas, setMarcas] = React.useState(() => marcasDe(propuesta));
  const marcar = (cambio: Partial<Marcas>) => setMarcas((antes) => ({ ...antes, ...cambio }));
  // Si la lista no carga y la propuesta no trae ninguna, no hay qué elegir, y no bloquea.
  const faltaElegir = !marcas.tecnologias.length && (!dia.disponibles.error || !!propuesta?.tecnologias.length);
  const empezar = () => void dia.empezar(nombre.trim(), marcas);
  return (
    <form
      className="space-y-5"
      onSubmit={(evento) => {
        evento.preventDefault();
        empezar();
      }}
    >
      {propuesta ? (
        <div>
          <h3 className="font-display text-tf-title font-semibold text-balance">{propuesta.empresa}</h3>
          <p className="text-tf-body text-muted-foreground tf-tnum">{propuesta.nif}</p>
        </div>
      ) : null}
      <Field label={propuesta ? "Así se llamará tu equipo" : "Nombre de tu empresa"} htmlFor="primer-nombre">
        <Input
          id="primer-nombre"
          value={nombre}
          maxLength={200}
          autoComplete="organization"
          className="h-11"
          onChange={(evento) => setNombre(evento.target.value)}
        />
      </Field>
      <QueVendes dia={dia} marcas={marcas} marcar={marcar} />
      {propuesta ? <LoQueSabemos propuesta={propuesta} marcas={marcas} marcar={marcar} /> : null}
      <div className="flex gap-2">
        <Button type="submit" className="h-11 flex-1" disabled={!nombre.trim() || faltaElegir || dia.ocupada}>
          {dia.ocupada ? "Creando tu equipo…" : propuesta ? "Sí, es mi empresa" : "Crear mi equipo"}
        </Button>
        <Button type="button" variant="outline" className="h-11" disabled={dia.ocupada} onClick={dia.volver}>
          {propuesta ? "No es" : "Volver"}
        </Button>
      </div>
      {faltaElegir ? (
        <button
          type="button"
          className={cn(ENLACE, "diana-tactil cursor-pointer disabled:cursor-not-allowed disabled:opacity-50")}
          disabled={!nombre.trim() || dia.ocupada}
          onClick={empezar}
        >
          Lo elijo luego
        </button>
      ) : null}
    </form>
  );
}

interface ConMarcas {
  marcas: Marcas;
  marcar: (cambio: Partial<Marcas>) => void;
}

function QueVendes({ dia: { propuesta, disponibles }, marcas, marcar }: ConMarcas & { dia: PrimerDiaEnCurso }) {
  const suyas = propuesta?.tecnologias ?? [];
  const familias = suyas.length
    ? suyas
    : (disponibles.data?.tecnologias_disponibles ?? []).map((tecnologia) => ({ tecnologia }));
  const alerta =
    textoAlerta(marcas.tecnologias.length) ??
    (familias.length ? "Marca al menos una: con eso sabemos qué licitaciones te encajan." : null);
  return (
    <Apartado titulo="Qué vendes" de={suyas.length ? DE_CONTRATOS : undefined}>
      {familias.length ? (
        <CasillasTecnologia
          familias={familias}
          elegidas={marcas.tecnologias}
          // En el orden en que se ven: las alertas son de las cinco primeras.
          onElegir={(elegidas) =>
            marcar({
              tecnologias: familias.map(({ tecnologia }) => tecnologia).filter((una) => elegidas.includes(una)),
            })
          }
        />
      ) : disponibles.error ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar la lista de tecnologías"
          error={disponibles.error}
          onRetry={() => void disponibles.refetch()}
        />
      ) : (
        <Skeleton className="h-40 w-full rounded-md" />
      )}
      {alerta ? <p className="text-tf-body text-muted-foreground">{alerta}</p> : null}
    </Apartado>
  );
}

function LoQueSabemos({ propuesta, marcas, marcar }: ConMarcas & { propuesta: Schemas["PropuestaDePerfil"] }) {
  const { importe_min, referencias, certificaciones, domicilio, es_pyme } = propuesta;
  const comunidades = comunidadesDe(propuesta);
  return (
    <>
      {comunidades.length || importe_min ? (
        <Apartado titulo="Limitar lo que ves">
          {comunidades.length ? (
            <Casilla
              texto={`Solo ${LISTA.format(comunidades)}`}
              marcada={marcas.comunidades}
              onMarcar={(comunidades) => marcar({ comunidades })}
            />
          ) : null}
          {importe_min ? (
            <Casilla
              texto={`Solo desde ${formatCurrency(importe_min)}`}
              marcada={marcas.importe}
              onMarcar={(importe) => marcar({ importe })}
            />
          ) : null}
        </Apartado>
      ) : null}
      {certificaciones.length || referencias.length ? (
        <Apartado titulo="Qué acreditas">
          {certificaciones.map(({ nombre, vigente_hasta }) => (
            <Casilla
              key={nombre}
              texto={`${nombre}, hasta el ${formatDate(vigente_hasta)}`}
              de={<RegistroDelCcn />}
              marcada={marcas.certificaciones.includes(nombre)}
              onMarcar={(marcada) =>
                marcar({
                  certificaciones: marcada
                    ? [...marcas.certificaciones, nombre]
                    : marcas.certificaciones.filter((otra) => otra !== nombre),
                })
              }
            />
          ))}
          {referencias.length ? (
            <>
              <Casilla
                texto={`${contratosEnTexto(referencias.length)} como ${referencias.length === 1 ? "referencia" : "referencias"}`}
                de={
                  referencias.length === TOPE_REFERENCIAS
                    ? "Las diez mayores de los últimos tres años"
                    : "Últimos tres años"
                }
                marcada={marcas.referencias}
                onMarcar={(referencias) => marcar({ referencias })}
              />
              <details className="text-tf-body pl-6">
                <summary className="text-primary cursor-pointer">Ver cuáles</summary>
                <ul className="space-y-1 pt-1">
                  {referencias.map(({ expediente_id, organo, anio, importe_eur }) => (
                    <li key={expediente_id} className="flex justify-between gap-3">
                      <span className="min-w-0">{[organo, anio].filter(Boolean).join(", ")}</span>{" "}
                      <span className="tf-tnum flex-none">
                        {importe_eur == null ? "sin importe" : formatCurrency(importe_eur)}
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            </>
          ) : null}
        </Apartado>
      ) : null}
      {domicilio || typeof es_pyme === "boolean" ? (
        <Apartado titulo="Tus datos">
          {domicilio ? (
            <Casilla
              texto={domicilio}
              de={<RegistroDelCcn />}
              marcada={marcas.domicilio}
              onMarcar={(domicilio) => marcar({ domicilio })}
            />
          ) : null}
          {typeof es_pyme === "boolean" ? (
            <Casilla
              texto={es_pyme ? "Pyme" : "No es pyme"}
              de={DE_CONTRATOS}
              marcada={marcas.pyme}
              onMarcar={(pyme) => marcar({ pyme })}
            />
          ) : null}
        </Apartado>
      ) : null}
    </>
  );
}

const RegistroDelCcn = () => (
  <a href={REGISTRO_CCN} target="_blank" rel="noopener noreferrer" className={cn(ENLACE, "diana-tactil")}>
    Registro del CCN
    <AvisoPestanaNueva />
  </a>
);

function Apartado({ titulo, de, children }: { titulo: string; de?: string; children: React.ReactNode }) {
  return (
    <fieldset className="min-w-0">
      <legend className="text-tf-body flex w-full items-baseline justify-between gap-3">
        <span className="font-semibold">{titulo}</span>
        {de ? <span className="text-muted-foreground">{de}</span> : null}
      </legend>
      {children}
    </fieldset>
  );
}

function Casilla({
  texto,
  de,
  marcada,
  onMarcar,
}: {
  texto: string;
  de?: React.ReactNode;
  marcada: boolean;
  onMarcar: (marcada: boolean) => void;
}) {
  const id = React.useId();
  return (
    <label className="text-tf-body flex min-h-9 cursor-pointer items-center gap-2 py-1.5">
      <Checkbox
        checked={marcada}
        onCheckedChange={onMarcar}
        aria-label={texto}
        aria-describedby={de ? id : undefined}
      />
      <span className="min-w-0 flex-1">{texto}</span>
      {de ? (
        <span id={id} className="text-muted-foreground max-w-1/2 text-right">
          {de}
        </span>
      ) : null}
    </label>
  );
}
