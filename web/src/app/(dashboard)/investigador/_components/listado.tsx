"use client";

/** La respuesta que son contratos: la criba en la banda y, en el papel, cómo salir de un cero y las listas. */

import { useMemo } from "react";
import { cn, formatNumber } from "@/lib/utils";
import { useCriba } from "../_hooks/use-criba";
import { useLimite } from "../_hooks/use-limite";
import { useNombreProcedimiento } from "../_hooks/use-nombre-procedimiento";
import { alertaDeFicha } from "../_lib/alerta";
import { estadoDe, limiteQueDaAlguno, masCercano, visibles, type Limites } from "../_lib/bajas";
import { repartoPorSector, type Criba } from "../_lib/criba";
import { bajaMinima, chipsDeFicha, compactar, quitarDeFicha } from "../_lib/ficha";
import { fraseDeBajas, tantoPorCiento, titularListado } from "../_lib/frases";
import { sueltas } from "../_lib/pasos";
import { DibujoCriba } from "./dibujo-criba";
import { DibujoCribaCompacto } from "./dibujo-criba-compacto";
import type { PropsCriba } from "./limite-baja";
import { Dudosos, Herramientas, ListaContratos, MostrarMas } from "./lista-contratos";
import { CrearAlerta } from "./resultados-herramientas";
import { EnEstrecho, Papel, Titulo, useAncho, Vacio, type PropsRespuesta } from "./respuesta-comun";
import { SiSueltas, type Salida } from "./si-sueltas";
import { Banda } from "./sobre-banda";

export function Listado(props: PropsRespuesta) {
  const { preguntas, respuesta, ficha, vigente } = props;
  const { corregir } = preguntas;
  const { criba, actual } = useCriba(respuesta);
  const ancho = useAncho();

  const pedida = bajaMinima(vigente);
  const { valor: limite, seMueve, mover, soltar } = useLimite(bajaMinima(ficha), pedida);
  const maxima = ficha.baja_max ?? null;
  const limites = useMemo<Limites>(() => ({ min: limite, max: maxima }), [limite, maxima]);
  const conBaja = limites.min !== null || limites.max !== null;

  const puntos = useMemo(() => criba?.puntos ?? [], [criba]);
  const bajas = useMemo(
    () => (conBaja && criba ? { puntos, cada: criba.cada, limites } : null),
    [conBaja, criba, puntos, limites],
  );
  const salidas = useSalidasDeUnCero(props, actual ? criba : null);
  // El dibujo de la respuesta anterior sigue a la vista, más tenue; el titular no dice nada de él.
  const uno = actual && criba?.cada === 1;
  const sector = ficha.sector ?? null;
  const sectores = useMemo(() => repartoPorSector(criba?.sectores, sector), [criba, sector]);
  const n = sector
    ? (sectores.find((s) => s.sector === sector)?.contratos ?? 0)
    : sectores.reduce((suma, s) => suma + s.contratos, 0);

  // Mientras se mueve el límite, lo que dice el dibujo; al soltarlo, lo que responde la API.
  const estados = seMueve && uno ? visibles(puntos, limites).map((p) => estadoDe(p, limites)) : null;
  const total = estados ? estados.filter((e) => e === "cumple").length : respuesta.total;
  const titular = titularListado({
    total,
    dudosos: estados ? estados.filter((e) => e === "duda").length : respuesta.total_dudosos,
    condiciones: chipsDeFicha(ficha, (codigo) => codigo).length,
    conBaja,
    haySalida: salidas.length > 0,
  });
  const frase =
    conBaja && actual && sectores.length > 0
      ? fraseDeBajas({
          n,
          comprobados: uno ? puntos.filter((p) => p.baja_pct != null && !p.duda).length : null,
          total,
          cercano: uno ? (masCercano(puntos, limites)?.baja_pct ?? null) : null,
        })
      : null;

  const dibujo: PropsCriba | null =
    sectores.length > 0
      ? {
          sectores,
          sector,
          n,
          bajas,
          deAntes: !actual,
          onSector: (nuevo) => corregir(compactar({ ...vigente, sector: nuevo ?? undefined })),
          onLimite: limite === null ? null : mover,
          onSoltarLimite: (minimo) => {
            if (minimo !== pedida) corregir({ ...vigente, baja_min: minimo });
            soltar();
          },
        }
      : null;
  const texto = <Titulo titular={titular}>{frase}</Titulo>;

  return (
    <>
      <Banda className={cn(dibujo && ancho && "pb-1")}>
        {dibujo && ancho ? (
          <DibujoCriba {...dibujo}>{texto}</DibujoCriba>
        ) : (
          <EnEstrecho texto={texto}>{dibujo && <DibujoCribaCompacto {...dibujo} />}</EnEstrecho>
        )}
      </Banda>
      <Listas {...props} salidas={salidas} />
    </>
  );
}

/** Qué soltar o aflojar para que haya alguno. */
export function useSalidasDeUnCero(
  { ficha, vigente, respuesta: { total }, preguntas: { corregir } }: PropsRespuesta,
  criba: Criba | null,
): Salida[] {
  const nombreProcedimiento = useNombreProcedimiento(ficha);
  if (total > 0 || !criba) return [];
  const salidas: Salida[] = sueltas(ficha, total, criba.pasos ?? [], nombreProcedimiento).map(
    ({ chip, contratos }) => ({
      clave: chip.campos.join(),
      titulo: `Quitar «${chip.texto}»`,
      cuantos: contratos,
      onElegir: () => corregir(quitarDeFicha(vigente, chip)),
    }),
  );
  const limites = { min: bajaMinima(ficha), max: ficha.baja_max ?? null };
  const menos = criba.cada === 1 ? limiteQueDaAlguno(criba.puntos ?? [], limites) : null;
  if (menos) {
    salidas.push({
      clave: "menos",
      titulo: `Pedir una baja desde el ${tantoPorCiento(menos.min)}`,
      cuantos: menos.cuantos,
      onElegir: () => corregir({ ...vigente, baja_min: menos.min }),
    });
  }
  return salidas;
}

/** El papel de un listado: los que cumplen, los dudosos y, si no hay ninguno, los que menos se alejan. */
export function Listas({
  preguntas: { contratos, corregir, mostrarMas, cargandoMas },
  respuesta: { total, total_dudosos: totalDudosos, dudosos = [], cercanos = [] },
  ficha,
  vigente,
  salidas = [],
  arriba,
  pie,
  ...marcado
}: PropsRespuesta & { salidas?: Salida[] }) {
  const lista = { limite: bajaMinima(ficha), ...marcado };
  const alerta = alertaDeFicha(vigente, useNombreProcedimiento(vigente));
  const loQueNoHara = alerta?.aviso && (
    <p className="text-tf-meta text-muted-foreground min-w-0 basis-full">{alerta.aviso}</p>
  );
  const herramientas = (
    <>
      <Herramientas
        ficha={vigente}
        corregir={corregir}
        ordenable={Math.max(total, dudosos.length) > 1}
        respondida={ficha}
        encontrados={total + totalDudosos}
        alerta={alerta && <CrearAlerta href={alerta.href} />}
      />
      {loQueNoHara}
    </>
  );
  return (
    <Papel arriba={arriba} pie={pie}>
      {salidas.length > 0 && <SiSueltas salidas={salidas} />}
      {contratos.length > 0 && (
        <ListaContratos
          titulo={totalDudosos > 0 ? "Los que cumplen" : "Contratos"}
          detalle={contratos.length < total && `${formatNumber(contratos.length)} de ${formatNumber(total)}`}
          herramientas={herramientas}
          contratos={contratos}
          grupo="cumple"
          pie={mostrarMas && <MostrarMas onClick={mostrarMas} cargando={cargandoMas} />}
          {...lista}
        />
      )}
      {dudosos.length > 0 && (
        <Dudosos
          dudosos={dudosos}
          total={totalDudosos}
          herramientas={contratos.length === 0 && herramientas}
          {...lista}
        />
      )}
      {total === 0 && cercanos.length > 0 && (
        <ListaContratos
          titulo="Los más cercanos"
          detalle="Se salen de un límite de los que pides, y son los que menos se alejan."
          contratos={cercanos}
          grupo="cercano"
          {...lista}
        />
      )}
      {contratos.length + dudosos.length + cercanos.length === 0 && <Vacio />}
      {/* Que hoy no haya ninguno es cuando más sirve. */}
      {alerta && contratos.length + dudosos.length === 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <CrearAlerta href={alerta.href} />
          {loQueNoHara}
        </div>
      )}
    </Papel>
  );
}
