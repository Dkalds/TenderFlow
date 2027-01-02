"use client";

import { useEffect, useMemo, useState } from "react";
import { FranjaAviso } from "@/components/layout/franja-fuentes-paradas";
import { Button } from "@/components/ui/button";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { conValor, filtrada, SIN_DATO, sinColumnas, sinDecirProvincia } from "../../_lib/en-plazo/filtros";
import { cuantas } from "../../_lib/en-plazo/orden";
import { enFrase } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { enfocarTitular } from "./titular";

const Accion = (props: { onClick: () => void; children: string }) => (
  <Button variant="link" size="xs" className="max-md:diana-tactil h-auto p-0" {...props} />
);

/** Lo que tarda en cargar sin que parezca que no va a llegar. Las cerradas son varios megas. */
const PACIENCIA_MS: Readonly<Record<Plazo, number>> = { abiertas: 5_000, cerradas: 20_000, todas: 20_000 };

/** Los reintentos automáticos pueden durar un cuarto de minuto: antes se ofrece no esperarlos. */
function Tarda({ plazo, onReintentar }: { plazo: Plazo; onReintentar: () => void }) {
  const [tarda, setTarda] = useState(false);
  useEffect(() => {
    if (tarda) return;
    const reloj = setTimeout(() => setTarda(true), PACIENCIA_MS[plazo]);
    return () => clearTimeout(reloj);
  }, [tarda, plazo]);
  if (!tarda) {
    return plazo === "abiertas" ? null : (
      <FranjaAviso>Las cerradas son decenas de miles: la primera vez tardan unos segundos.</FranjaAviso>
    );
  }
  return (
    <FranjaAviso>
      <span className="font-medium">La lista tarda más de lo normal.</span>{" "}
      <Accion
        onClick={() => {
          enfocarTitular();
          setTarda(false);
          onReintentar();
        }}
      >
        Reintentar
      </Accion>
    </FranjaAviso>
  );
}

/** Las que la provincia elegida deja fuera solo porque su anuncio no la dice. */
function SinProvincia({ mesa }: { mesa: Mesa }) {
  const { filas, filtros, rotulo, estado, filtrar } = mesa;
  const fuera = useMemo(() => sinDecirProvincia(filas, filtros), [filas, filtros]);
  if (!fuera) return null;
  const [comunidad, ...otras] = fuera.comunidades;
  const de = otras.length || comunidad === SIN_DATO ? "" : ` de ${rotulo("ccaa", comunidad)}`;
  return (
    <FranjaAviso>
      <span className="font-medium">
        {cuantas(fuera.n)}
        {de} no {fuera.n === 1 ? "dice" : "dicen"} su provincia
      </span>{" "}
      y {fuera.n === 1 ? "está" : "están"} fuera de la lista.{" "}
      <Accion
        onClick={() => {
          enfocarTitular();
          filtrar(conValor(estado.filtros, "provincia", SIN_DATO, "alterna"));
        }}
      >
        {fuera.n === 1 ? "Incluirla" : "Incluirlas"}
      </Accion>
    </FranjaAviso>
  );
}

/** Los filtros que se pusieron con otras a la vista y aquí no dicen nada: el Score, entre las cerradas. */
function Sobrantes({ mesa: { sobrantes, estado, filtrar } }: { mesa: Mesa }) {
  if (sobrantes.length === 0) return null;
  const uno = sobrantes.length === 1;
  return (
    <FranjaAviso>
      <span className="font-medium">
        Las {estado.plazo} no traen {sobrantes.map(enFrase).join(" ni ")}.
      </span>{" "}
      La lista está sin {uno ? "ese filtro" : "esos filtros"}.{" "}
      <Accion
        onClick={() => {
          enfocarTitular();
          filtrar(sinColumnas(estado.filtros, sobrantes));
        }}
      >
        {uno ? "Quitarlo" : "Quitarlos"}
      </Accion>
    </FranjaAviso>
  );
}

/** Lo que le falta a la lista que se está viendo, y cómo arreglarlo. */
export function AvisosEnPlazo({ mesa }: { mesa: Mesa }) {
  const { plazo } = mesa.estado;
  const { q, etiqueta } = mesa.estado.filtros;
  if (mesa.error != null) return null;
  return (
    <>
      {mesa.cargando && <Tarda key={plazo} plazo={plazo} onReintentar={mesa.reintentar} />}
      <Sobrantes mesa={mesa} />
      {mesa.sinLasDeHoy && (
        <FranjaAviso>
          <span className="font-medium">Pueden faltar las que han cerrado hoy.</span>{" "}
          <Accion
            onClick={() => {
              enfocarTitular();
              mesa.reintentar();
            }}
          >
            Reintentar
          </Accion>
        </FranjaAviso>
      )}
      {mesa.faltan.length > 0 && (
        <FranjaAviso>
          <span className="font-medium">
            No hemos podido{" "}
            {[
              mesa.faltan.includes("score") && "calcular el Score",
              mesa.faltan.includes("pliegos") && "leer los pliegos",
              mesa.faltan.includes("basados") && "contar los contratos basados",
            ]
              .filter(Boolean)
              .join(" ni ")}
            .
          </span>{" "}
          {mesa.faltan.some((columna) => filtrada(mesa.estado.filtros, columna))
            ? "La lista está sin ese filtro."
            : "Están todas las licitaciones, sin ese dato."}{" "}
          <Accion
            onClick={() => {
              enfocarTitular();
              mesa.reintentar();
            }}
          >
            Reintentar
          </Accion>
        </FranjaAviso>
      )}
      {mesa.volverABuscar && (
        <FranjaAviso>
          <span className="font-medium">
            No hemos podido buscar {[q && `«${q}»`, etiqueta && "la etiqueta"].filter(Boolean).join(" ni ")}.
          </span>{" "}
          La lista está sin ese filtro.{" "}
          <Accion
            onClick={() => {
              // El aviso se va al pulsar, y con él este botón.
              enfocarTitular();
              mesa.volverABuscar?.();
            }}
          >
            Reintentar
          </Accion>
        </FranjaAviso>
      )}
      {!mesa.buscando && <SinProvincia mesa={mesa} />}
    </>
  );
}
