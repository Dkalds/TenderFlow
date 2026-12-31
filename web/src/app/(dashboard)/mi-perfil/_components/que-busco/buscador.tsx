"use client";

/** «¿Echas en falta alguna?»: busca entre las abiertas y enseña por qué te llega, o por qué no. */

import { useState } from "react";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { useBusquedaDeAbiertas } from "../../_hooks/use-encaje";
import { BuscadorDeBanda } from "../buscador-de-banda";

export function Buscador({ onElegir }: { onElegir: (licitacionId: string) => void }) {
  const [texto, setTexto] = useState("");
  const { data, buscado, error } = useBusquedaDeAbiertas(texto);
  return (
    <BuscadorDeBanda
      id="mp-busca"
      etiqueta="¿Echas en falta alguna?"
      placeholder="ENAIRE, Ibermutua, tableta"
      texto={texto}
      onTexto={setTexto}
      abierto={texto.trim().length > 1 && buscado.length > 1}
      error={error}
      vacio="Ninguna abierta con ese nombre."
      resultados={data?.map((l) => ({
        id: l.id_externo,
        titulo: l.organo_contratacion ?? "Órgano sin publicar",
        detalle: <TituloLicitacion titulo={l.titulo} />,
      }))}
      onElegir={(id) => {
        setTexto("");
        onElegir(id);
      }}
    />
  );
}
