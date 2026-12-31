"use client";

/** «Lo que haces» y «Lo que no quieres ver»: palabras y CPV, cada uno con lo que trae hoy. */

import { useState, type ReactNode } from "react";
import { Bell, Minus, Plus, X, type LucideIcon } from "lucide-react";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Pista } from "@/components/ui/pista";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import type { Schemas, ScoringPreview } from "@/lib/api-types";
import { cn, formatNumber } from "@/lib/utils";
import type { Perfil } from "../../_hooks/use-perfil-scoring";
import { leerIntereses, mismaPalabra, sugerirCpvs } from "../../_lib/intereses";

type Sugerencia = Schemas["PalabraConCuenta"];

const TONO = {
  normal: "border-primary-line bg-primary-selected",
  /** Trae de todo: el chequeo propone quitarla. */
  amplia: "border-warning/30 bg-warning/10",
  /** Hoy no trae nada. */
  vacia: "border-border text-muted-foreground border-dashed",
  apartada: "border-divider bg-muted",
};

/** Una palabra elegida, lo que trae y el botón que la quita. */
function Elegida({
  texto,
  cuenta,
  tono,
  accion,
  conAviso = false,
  onQuitar,
}: {
  texto: string;
  /** Sin él, todavía no se sabe. */
  cuenta: number | undefined;
  tono: keyof typeof TONO;
  accion: string;
  conAviso?: boolean;
  onQuitar: () => void;
}) {
  return (
    <li className={cn("text-tf-body inline-flex min-h-8 max-w-full items-center rounded-md border", TONO[tono])}>
      <span className="min-w-0 truncate py-1 pl-2.5 font-medium">{texto}</span>
      {cuenta !== undefined && (
        <Pista contenido={cuenta === 1 ? "Hoy la lleva 1 abierta" : `Hoy la llevan ${formatNumber(cuenta)} abiertas`}>
          <span className="tf-tnum pl-2 font-semibold">{formatNumber(cuenta)}</span>
        </Pista>
      )}
      {conAviso && (
        <Pista contenido="Te avisa cuando salga">
          <span className="grid pl-1.5" role="img" aria-label="Con aviso">
            <Bell className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
        </Pista>
      )}
      <button
        type="button"
        onClick={onQuitar}
        aria-label={accion}
        className="diana-tactil hover:text-destructive grid h-8 w-8 flex-none cursor-pointer place-items-center rounded-md transition-colors"
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </li>
  );
}

function Sugeridas({
  palabras,
  nombre,
  verbo,
  icono: Icono,
  onElegir,
}: {
  palabras: readonly Sugerencia[];
  nombre: string;
  verbo: string;
  icono: LucideIcon;
  onElegir: (termino: string) => void;
}) {
  return (
    <ul aria-label={nombre} className="mt-2 flex flex-wrap gap-1.5">
      {palabras.map(({ termino, licitaciones }) => (
        <li key={termino}>
          <Button size="sm" variant="outline" aria-label={`${verbo} ${termino}`} onClick={() => onElegir(termino)}>
            <Icono aria-hidden="true" />
            {termino}
            <span className="text-muted-foreground tf-tnum">{formatNumber(licitaciones)}</span>
          </Button>
        </li>
      ))}
    </ul>
  );
}

function Entrada({
  id,
  etiqueta,
  valor,
  onCambio,
  onAnadir,
}: {
  id: string;
  etiqueta: string;
  valor: string;
  onCambio: (valor: string) => void;
  onAnadir: () => void;
}) {
  return (
    <form
      className="mt-1 flex gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onAnadir();
      }}
    >
      <Input
        id={id}
        aria-label={etiqueta}
        placeholder={etiqueta}
        autoComplete="off"
        value={valor}
        onChange={(e) => onCambio(e.target.value)}
        className="flex-1"
      />
      <Button type="submit" variant="outline" disabled={!valor.trim()}>
        Añadir
      </Button>
    </form>
  );
}

const Lista = ({ nombre, children }: { nombre: string; children: ReactNode }) => (
  <ul aria-label={nombre} className="mt-3 flex flex-wrap gap-1.5">
    {children}
  </ul>
);

export function LoQueHaces({ perfil, previa }: { perfil: Perfil; previa: ScoringPreview | undefined }) {
  const [texto, setTexto] = useState("");
  const catalogo = useMetaFilters().data?.cpv_nombres ?? [];
  const { afinidad_keywords: palabras, cpvs } = perfil.valores;
  const amplias = (previa?.chequeo ?? []).filter((h) => h.codigo === "palabra_amplia").map((h) => h.termino);
  const porNombre = sugerirCpvs(texto, catalogo, cpvs);
  const sugeridas = (previa?.sugerencias?.anadir ?? []).filter(
    ({ termino }) => !palabras.some((palabra) => mismaPalabra(palabra, termino)),
  );

  const anadir = (nuevos: { palabras?: string[]; cpvs?: string[] }) => {
    perfil.anadirIntereses(nuevos);
    setTexto("");
  };

  return (
    <Panel>
      <PanelTitle as="h2" title="Lo que haces" />
      <Entrada
        id="mp-nueva"
        etiqueta="Añade una palabra o un CPV"
        valor={texto}
        onCambio={setTexto}
        onAnadir={() => anadir(leerIntereses(texto))}
      />
      {porNombre.length > 0 && (
        <ul aria-label="CPV que coinciden" className="mt-1.5">
          {porNombre.map(({ codigo, nombre }) => (
            <li key={codigo}>
              <button
                type="button"
                onClick={() => anadir({ cpvs: [codigo] })}
                aria-label={`Añadir el CPV ${codigo}, ${nombre}`}
                className="text-tf-meta hover:bg-primary-hover flex min-h-8 w-full items-center gap-2 rounded-md px-2 text-left transition-colors"
              >
                <Plus className="text-primary h-3.5 w-3.5 flex-none" aria-hidden="true" />
                <span className="min-w-0 truncate">{nombre}</span>
                <span className="text-muted-foreground tf-tnum flex-none">CPV {codigo}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {palabras.length + cpvs.length > 0 && (
        <Lista nombre="Tus palabras y tus CPV">
          {palabras.map((palabra) => {
            const dato = previa?.palabras?.find(({ termino }) => mismaPalabra(termino, palabra));
            return (
              <Elegida
                key={palabra}
                texto={palabra}
                cuenta={dato?.abiertas}
                conAviso={dato?.con_alerta}
                tono={amplias.includes(palabra) ? "amplia" : dato?.abiertas === 0 ? "vacia" : "normal"}
                accion={`Quitar ${palabra}`}
                onQuitar={() => perfil.quitarPalabra(palabra)}
              />
            );
          })}
          {cpvs.map((codigo) => {
            const dato = previa?.cpvs?.find((cpv) => cpv.codigo === codigo);
            return (
              <Elegida
                key={codigo}
                texto={dato?.nombre ? `${dato.nombre} (CPV ${codigo})` : `CPV ${codigo}`}
                cuenta={dato?.abiertas}
                tono={dato?.abiertas === 0 ? "vacia" : "normal"}
                accion={`Quitar el CPV ${codigo}`}
                onQuitar={() => perfil.quitarCpv(codigo)}
              />
            );
          })}
        </Lista>
      )}
      {sugeridas.length > 0 && (
        <>
          <h3 className="text-tf-meta mt-4 font-semibold">También sale en lo que abres</h3>
          <Sugeridas
            palabras={sugeridas}
            nombre="Palabras de lo que abres"
            verbo="Añadir"
            icono={Plus}
            onElegir={(termino) => anadir({ palabras: [termino] })}
          />
        </>
      )}
    </Panel>
  );
}

export function LoQueNoQuieresVer({ perfil, previa }: { perfil: Perfil; previa: ScoringPreview | undefined }) {
  const [texto, setTexto] = useState("");
  const { excluidas } = perfil.valores;
  const sugeridas = (previa?.sugerencias?.apartar ?? []).filter(
    ({ termino }) => !excluidas.some((palabra) => mismaPalabra(palabra, termino)),
  );

  return (
    <Panel>
      <PanelTitle as="h2" title="Lo que no quieres ver" />
      <Entrada
        id="mp-excluir"
        etiqueta="Aparta una palabra"
        valor={texto}
        onCambio={setTexto}
        onAnadir={() => {
          const { palabras, cpvs } = leerIntereses(texto);
          perfil.excluir([...palabras, ...cpvs]);
          setTexto("");
        }}
      />
      {excluidas.length > 0 && (
        <Lista nombre="Palabras apartadas">
          {excluidas.map((palabra) => (
            <Elegida
              key={palabra}
              texto={palabra}
              cuenta={previa?.excluidas?.find(({ termino }) => mismaPalabra(termino, palabra))?.licitaciones}
              tono="apartada"
              accion={`Volver a ver ${palabra}`}
              onQuitar={() => perfil.volverAVer(palabra)}
            />
          ))}
        </Lista>
      )}
      <p className="text-tf-meta text-muted-foreground mt-2 text-pretty">
        {excluidas.length > 0
          ? "Lo que lleva estas palabras no llega a tu Radar ni a tus avisos."
          : `Nada todavía.${sugeridas.length > 0 ? " Estas palabras salen en lo que ahora es para ti:" : ""}`}
      </p>
      {sugeridas.length > 0 && (
        <Sugeridas
          palabras={sugeridas}
          nombre="Palabras que podrías apartar"
          verbo="No quiero ver"
          icono={Minus}
          onElegir={(termino) => perfil.excluir([termino])}
        />
      )}
    </Panel>
  );
}
