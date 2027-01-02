"use client";

import { useMemo } from "react";
import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { useHidratado } from "@/hooks/use-hidratado";
import { usePipelineAgenda, usePursuitMetrics } from "@/hooks/use-pursuits";
import { faltaPerfil, useRadar } from "@/hooks/use-radar";
import { useSeguimiento } from "@/hooks/use-seguimiento";
import { useFilterParams, useFilters } from "@/lib/filters";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { diaISO } from "@/lib/utils";
import { despachadasDe, diasDeCierres, diasDesde, marcasDe, otrasDe, paraTiDe, tuyasDe } from "../_lib/cierres";
import { CIERRES, ventanaDeCierres } from "../_lib/prefetch";
import { accionesDeHoy, puertaAgenda, puertaLicitaciones, puertaOportunidades, puertaRadar } from "../_lib/puertas";
import { titularDe } from "../_lib/titular";
import { useCierres } from "./use-cierres";
import { useEnAmbito } from "./use-en-ambito";
import { useNovedades } from "./use-novedades";

/** Hasta aquí cada licitación en plazo lleva su nombre en el mapa. */
const POCAS = 12;

/** Filtros del ámbito que el Radar no aplica y aquí no se comprueban en su fila: con uno puesto no recomienda nada. */
const INCOMPROBABLES = ["q", "provincia", "procedimiento", "estado"];

/**
 * Todo lo que enseña el Resumen, ya leído: qué cierra en los próximos 30 días,
 * qué es tuyo, qué te recomienda el Radar y a dónde se va desde aquí.
 *
 * Cada consulta falla por su cuenta. Sin los cierres no hay mapa y se dice; sin
 * la agenda falta lo tuyo y el titular no afirma que no haya nada; lo demás se
 * queda en su puerta.
 */
export function useCosta() {
  // La agenda, el tablero y el Radar salen de la organización activa, que solo
  // conoce el navegador y puede estar ya en caché al hidratar.
  const hidratado = useHidratado();
  const filtros = useFilters();
  const ambito = useFilterParams();
  const { ccaas, tecnologias, importeMin, importeMax, rango } = filtros;

  const cierres = useFilteredQuery(
    [...CIERRES.baseKey],
    CIERRES.url,
    { staleTime: 2 * 60_000, meta: META_ERROR_EN_LINEA },
    ventanaDeCierres(),
  );
  const agenda = usePipelineAgenda({
    soloMios: false,
    tecnologia: tecnologias.join(",") || null,
    ccaa: ccaas.join(",") || null,
  });
  const radar = useRadar(tecnologias[0] ?? null);
  // Lo que ya sigues no se recomienda, como en la bandeja del Radar.
  const { ids: seguidas, isLoading: cargandoSeguidas } = useSeguimiento("licitacion");
  const cargandoRadar = radar.isLoading || cargandoSeguidas;
  const metricas = usePursuitMetrics();
  const novedades = useNovedades();

  const hoy = cierres.data?.desde ?? diaISO();
  const enPlazo = cierres.data?.kpis.abiertas;
  const caben = enPlazo != null && enPlazo > 0 && enPlazo <= POCAS;
  const lista = useCierres({ desde: hoy, limite: POCAS }, caben);
  // Sin sus nombres se enseñan como cuando son muchas: puntos, y el tramo con más cierres. Igual
  // si falta alguna: un sistema dinámico que sigue vivo está en plazo y no cierra.
  const sonPocas = caben && !lista.isError && !(lista.data && lista.data.items.length < enPlazo);

  const equipo = useMemo(() => {
    const items = agenda.data?.items ?? [];
    const [enPlazo, despachadas] = [tuyasDe(items, hoy), despachadasDe(items, hoy)];
    return { enPlazo, despachadas, ids: new Set([...enPlazo, ...despachadas].map(({ id }) => id)) };
  }, [agenda.data, hoy]);
  const enAmbito = useEnAmbito([...equipo.ids]);
  const { dentro } = enAmbito;

  // El Radar se pide con una sola tecnología: con varias, lo mejor de la primera no es lo mejor del ámbito.
  const incomprobable = tecnologias.length > 1 || INCOMPROBABLES.some((clave) => clave in ambito);
  const puntuadas = radar.data?.items;
  const { tuyas, despachadas, paraTi, otras } = useMemo(() => {
    const enElAmbito = ({ id }: { id: string }) => !dentro || dentro.has(id);
    const recomendadas = paraTiDe(puntuadas ?? [], equipo.ids, seguidas, hoy, {
      ccaas,
      importeMin,
      importeMax,
      publicadas: rango,
      incomprobable,
    });
    return {
      tuyas: equipo.enPlazo.filter(enElAmbito),
      despachadas: equipo.despachadas.filter(enElAmbito),
      paraTi: recomendadas,
      otras: sonPocas ? otrasDe(lista.data?.items ?? [], equipo.ids, recomendadas, hoy) : [],
    };
  }, [
    equipo,
    dentro,
    puntuadas,
    seguidas,
    lista.data,
    sonPocas,
    hoy,
    ccaas,
    importeMin,
    importeMax,
    rango,
    incomprobable,
  ]);

  const pico = sonPocas ? null : cierres.data?.tramo_pico;
  const tramo = useMemo(
    () => (pico ? { ...pico, de: diasDesde(hoy, pico.desde), a: diasDesde(hoy, pico.hasta) } : null),
    [pico, hoy],
  );
  const dias = useMemo(() => diasDeCierres(cierres.data?.dias ?? [], hoy), [cierres.data, hoy]);
  const marcas = useMemo(() => marcasDe(tuyas, paraTi, otras, sonPocas), [tuyas, paraTi, otras, sonPocas]);

  // Con algo tuyo el titular ya se sabe; sin nada depende de si la cuenta
  // empieza ahora y de lo que recomiende el Radar.
  const faltaTitular =
    !hidratado ||
    cierres.isPending ||
    agenda.isPending ||
    enAmbito.isPending ||
    (tuyas.length === 0 && (metricas.isPending || cargandoRadar || (sonPocas && lista.isPending)));
  const reparto = metricas.data?.oportunidades_por_estado ?? [];
  const mercado = cierres.data;
  const sinPerfil = hidratado && faltaPerfil(radar.data?.signals);

  const titular =
    faltaTitular || !mercado
      ? null
      : titularDe({
          hoy,
          enPlazo: mercado.kpis.abiertas,
          cierranHoy: mercado.kpis.vencen_hoy,
          proximo: dias.find(({ dia }) => dia > 0) ?? null,
          diaPico: mercado.dia_pico ? diasDesde(hoy, mercado.dia_pico.fecha) : null,
          tuyas,
          acciones: agenda.data ? accionesDeHoy(agenda.data) : 0,
          despachadaHoy: despachadas.some(({ dias }) => dias === 0),
          otras: [...paraTi, ...otras],
          sinPerfil,
          cuentaNueva: reparto.length > 0 && reparto.every(({ n }) => n === 0),
          sinAgenda: !agenda.data || enAmbito.error != null,
          conFiltros: Object.keys(ambito).length > 0,
        });

  return {
    hoy,
    mercado,
    titular,
    sinPerfil,
    dias,
    /**
     * A cuántos días cierra cada una del equipo, por su id: también las ya presentadas y las
     * que no caben con nombre en `marcas`.
     */
    delEquipo: new Map([...despachadas.filter(({ cuenta }) => cuenta), ...tuyas].map(({ id, dias }) => [id, dias])),
    marcas,
    tramo,
    sonPocas,
    /** El mapa se pinta de una vez: con lo del Radar por llegar, sus marcas moverían las demás. */
    mapaListo: titular != null && !cargandoRadar && !(sonPocas && lista.isPending),
    /** Algo de lo que se ve es del ámbito anterior. */
    anterior: [cierres, agenda, enAmbito, radar].some((consulta) => consulta.isPlaceholderData),
    error: mercado ? null : cierres.error,
    reintentar: () => {
      for (const consulta of [cierres, agenda, enAmbito, radar, metricas, lista]) {
        if (consulta.error) void consulta.refetch();
      }
    },
    quitarFiltros: filtros.resetFilters,
    puertas: [
      {
        destino: "Agenda",
        href: "/mi-pipeline",
        puerta: hidratado && agenda.data ? puertaAgenda(agenda.data) : null,
        falla: agenda.isError,
      },
      {
        destino: "Radar",
        href: "/radar",
        puerta: hidratado && radar.data && !cargandoSeguidas ? puertaRadar(radar.data, seguidas) : null,
        falla: radar.error != null,
      },
      {
        destino: "Oportunidades",
        href: "/oportunidades",
        puerta: hidratado && metricas.data ? puertaOportunidades(metricas.data) : null,
        falla: metricas.isError,
      },
      {
        destino: "Licitaciones",
        href: "/detalle",
        // Las nuevas son su cifra: se espera a saberlas, con el total del mismo
        // ámbito, y solo si fallan dice el total.
        puerta:
          hidratado && mercado && !cierres.isPlaceholderData && !novedades.isPending
            ? puertaLicitaciones(mercado.kpis.abiertas, hoy, novedades.data, rango.desde)
            : null,
        falla: cierres.isError,
      },
    ],
  };
}

export type Costa = ReturnType<typeof useCosta>;
