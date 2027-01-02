"use client";

/**
 * Cuántos son, cuánto suman o una media suya, también por año. Cada cifra lleva a sus
 * contratos, y de una suma se puede apartar uno para ver cuánto pesa.
 */

import { useMemo, useState } from "react";
import { PanelEmpty } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { cn, formatCompactCurrency, formatPercent } from "@/lib/utils";
import { useCriba } from "../_hooks/use-criba";
import { CIFRA, contratosDetras, tituloListado, type Aviso } from "../_lib/ficha";
import { contratos, type Titular } from "../_lib/frases";
import { Apartar, LoQuePesa, type Cifra, type Salida } from "./apartar";
import { ColumnasPorAnio, Monton, PapelCifras } from "./cifras-papel";
import { DibujoVasos, type Vaso } from "./dibujo-vasos";
import { OtraLista } from "./otra-lista";
import { EnEstrecho, Papel, SinCuenta, Titulo, useAncho, Vacio, type PropsRespuesta } from "./respuesta-comun";
import { Banda } from "./sobre-banda";
import { Sumandos } from "./sumandos";

/** Lo apartado de una cuenta que sí sale en el listado; a lo demás le falta un dato que la lista exige. */
const EN_LA_LISTA: Aviso["tipo"][] = ["tecnologia_posible", "baja_dudosa", "avisos_agregados", "sin_fecha"];

function RecuentoACero({ preguntas: { corregir }, respuesta, vigente, arriba, pie }: PropsRespuesta) {
  const avisos = respuesta.avisos ?? [];
  return (
    <>
      <Banda>
        <Titulo titular={{ primera: `${tituloListado(0, avisos.length)}.`, segunda: null, espera: false }} />
      </Banda>
      <Papel arriba={arriba} pie={pie}>
        {avisos.some((a) => EN_LA_LISTA.includes(a.tipo)) ? (
          <PanelEmpty
            title="Los que podrían cumplir se han apartado"
            action={
              <Button type="button" variant="outline" size="sm" onClick={() => corregir(contratosDetras(vigente))}>
                Ver los contratos
              </Button>
            }
          />
        ) : (
          <Vacio />
        )}
      </Papel>
    </>
  );
}

/** Cómo se dice una cifra en el titular, y cómo la del año de antes. */
function enTitular(salida: Salida, valor: number, laDeAntes = false): string {
  if (salida === "recuento") return contratos(valor);
  if (salida === "baja_media") return `${laDeAntes ? "Del" : "Baja media del"} ${formatPercent(valor)}`;
  const deMedia = laDeAntes ? "" : " de media";
  if (salida === "media_ofertas") return `${CIFRA.media_ofertas.dice(valor)} ofertas${deMedia}`;
  return `${formatCompactCurrency(valor)}${salida === "media_adjudicado" ? deMedia : ""}`;
}

const DE_QUE: Record<Salida, string> = {
  recuento: ".",
  baja_media: "",
  suma_adjudicado: " adjudicados",
  suma_presupuesto: " de presupuesto",
  media_adjudicado: "",
  media_ofertas: "",
};

function titularCifras(salida: Salida, cifras: readonly Cifra[], porAnio: boolean): Titular {
  const [ahora, antes] = cifras.filter((c) => c.valor != null);
  if (!ahora || ahora.valor == null) return { primera: `${CIFRA[salida].titulo}.`, segunda: null, espera: false };
  if (!porAnio) {
    return {
      primera: `${enTitular(salida, ahora.valor)}${DE_QUE[salida]}`,
      segunda: salida === "recuento" ? null : `en ${contratos(ahora.contratos)}.`,
      espera: false,
    };
  }
  return {
    primera: `${enTitular(salida, ahora.valor)} en ${ahora.anio}.`,
    segunda: antes?.valor == null ? null : `${enTitular(salida, antes.valor, true)} en ${antes.anio}.`,
    espera: false,
  };
}

export function Cifras(props: PropsRespuesta & { salida: Salida }) {
  const { preguntas, respuesta, ficha, vigente, salida, arriba, pie, ...marcado } = props;
  const { corregir } = preguntas;
  const ancho = useAncho();
  const { criba } = useCriba(respuesta);
  const [anioElegido, setAnio] = useState<string | null>(null);
  const [apartados, setApartados] = useState<ReadonlySet<string>>(new Set());

  const porAnio = Boolean(ficha.por_anio);
  const esSuma = salida === "suma_adjudicado" || salida === "suma_presupuesto";
  /** Del año más reciente al más antiguo. */
  const todas = useMemo(
    () => [...(respuesta.cifras ?? [])].sort((a, b) => (b.anio ?? 0) - (a.anio ?? 0)),
    [respuesta.cifras],
  );
  const puntos = useMemo(() => (esSuma ? (criba?.puntos ?? []) : []), [criba, esSuma]);

  // shortcut: lo que un contrato pone en otro año solo se resta si también está entre los mayores de ese
  // año (300 entre todos), si hiciera falta exacto, que la API dé cada contrato entero.
  /** Las de la API, menos lo que se aparte. */
  const cifras = useMemo(() => {
    const fuera = puntos.filter((p) => apartados.has(p.id_externo));
    return todas.map((c) => {
      const suyos = fuera.filter((p) => !porAnio || p.anio === c.anio);
      if (suyos.length === 0 || c.valor == null) return c;
      const quedan = c.contratos - suyos.length;
      // Sin ninguno es cero: la resta, con céntimos, deja un resto que se leería «-0 €».
      const valor = quedan === 0 ? 0 : suyos.reduce((resto, p) => resto - (p.importe ?? 0), c.valor);
      return { ...c, valor, contratos: quedan };
    });
  }, [todas, puntos, apartados, porAnio]);

  const vasos = useMemo<Vaso[]>(
    () =>
      puntos.length === 0
        ? []
        : [...todas].reverse().map(({ anio, contratos: n }) => ({
            clave: String(anio),
            nombre: porAnio ? String(anio) : null,
            cifra: contratos(n),
            total: n,
            puntos: puntos.filter((p) => !porAnio || p.anio === anio),
          })),
    [puntos, todas, porAnio],
  );

  if (!todas.some((c) => c.contratos > 0)) {
    return salida === "recuento" ? <RecuentoACero {...props} /> : <SinCuenta {...props} />;
  }

  // Con lo apartado también: quitar el único de un año no lo quita de la lista.
  const anios = todas.filter((c) => c.contratos > 0).map((c) => String(c.anio));
  const elegido = anioElegido ?? anios[0];
  const vaso = vasos.find((v) => v.clave === elegido) ?? vasos.at(-1);
  const alternar = (id: string) =>
    setApartados((antes) => {
      const nuevos = new Set(antes);
      if (!nuevos.delete(id)) nuevos.add(id);
      return nuevos;
    });

  const texto = (
    <div>
      {/* Apartar cambia la cifra sin volver a preguntar: se anuncia aquí. */}
      <div aria-live="polite" aria-atomic="true">
        <Titulo titular={titularCifras(salida, cifras, porAnio)}>
          {esSuma && vaso && <LoQuePesa {...{ cifras, vasos, apartados, salida }} />}
        </Titulo>
      </div>
      {vasos.length > 0 && <Apartar {...{ cifras, vasos, apartados }} onAlternar={alternar} />}
    </div>
  );

  return (
    <>
      <Banda className={cn(ancho && porAnio && "pb-1")}>
        {ancho && vasos.length > 0 ? (
          <DibujoVasos
            vasos={vasos}
            elegido={porAnio ? elegido : vasos[0].clave}
            onElegir={setAnio}
            apartados={apartados}
          >
            {texto}
          </DibujoVasos>
        ) : ancho && porAnio && salida === "recuento" ? (
          <ColumnasPorAnio cifras={cifras} elegido={elegido} onElegir={setAnio}>
            {texto}
          </ColumnasPorAnio>
        ) : (
          <EnEstrecho texto={texto}>
            {!porAnio && salida === "recuento" && <Monton n={todas[0].contratos} />}
          </EnEstrecho>
        )}
      </Banda>
      <Papel arriba={arriba} pie={pie}>
        <PapelCifras
          salida={salida}
          cifras={cifras}
          porAnio={porAnio}
          onContratos={(anio) => corregir(contratosDetras(vigente, { anio }))}
        />
        {vaso && (
          <Sumandos
            // Cada año empieza por sus mayores.
            key={vaso.clave}
            vaso={vaso}
            importeDe={salida === "suma_presupuesto" ? "de presupuesto" : "adjudicado"}
            apartados={apartados}
            onAlternar={alternar}
            anios={porAnio && anios.length > 1 ? [...anios].reverse() : []}
            onAnio={setAnio}
          />
        )}
        {ancho && porAnio && salida === "recuento" && (
          <OtraLista
            key={elegido}
            ficha={contratosDetras(ficha, { anio: Number(elegido) })}
            titulo={`Contratos de ${elegido}`}
            {...marcado}
          />
        )}
      </Papel>
    </>
  );
}
