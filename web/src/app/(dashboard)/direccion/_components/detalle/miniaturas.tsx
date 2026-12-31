/**
 * El dibujo de cada capa, en 150 × 44 y con los mismos datos: con la capa
 * cerrada ya se ve la forma de la respuesta. Sin datos no hay dibujo.
 */
import type { ReactNode } from "react";

import type { Schemas } from "@/lib/api-types";
import type { Capa } from "../../_lib/capas";
import type { Corte } from "../../_lib/formato";

type Cuadro = Schemas["CuadroDireccion"];

const ANCHO = 150;
const ALTO = 44;

function previsto({ cumbre, objetivo }: Cuadro) {
  if (!cumbre || !objetivo) return null;
  const { fin_previsto_eur: previstas, fin_historico_eur: historico } = cumbre;
  const mayor = Math.max(objetivo.objetivo_eur ?? 0, previstas, historico ?? 0, 1);
  const alto = (valor: number) => (valor / mayor) * (ALTO - 4);
  const barra = (x: number, valor: number, opacity = 1) => (
    <rect x={x} y={ALTO - alto(valor)} width="34" height={alto(valor)} rx="2" opacity={opacity} />
  );
  return (
    <>
      {barra(60, previstas, 0.35)}
      {barra(60, Math.min(objetivo.ganado_eur, previstas))}
      {historico != null ? barra(100, historico) : null}
      {objetivo.objetivo_eur != null ? (
        <rect x="52" y={ALTO - alto(objetivo.objetivo_eur) - 2} width="90" height="2" />
      ) : null}
    </>
  );
}

function donde(corte: Corte | undefined) {
  const filas = (corte?.filas ?? []).slice(0, 3);
  if (filas.length === 0) return null;
  return (
    <>
      {filas.map((fila, i) => {
        const bajo = (fila.intervalo_bajo ?? 0) * ANCHO;
        const alto = (fila.intervalo_alto ?? 0) * ANCHO;
        const claro = fila.posicion == null || fila.posicion === "en_linea";
        return (
          <rect
            key={fila.clave}
            x={bajo}
            y={4 + i * 14}
            width={alto - bajo}
            height="8"
            rx="4"
            opacity={claro ? 0.35 : 0.95}
          />
        );
      })}
      {corte?.media != null ? <rect x={corte.media * ANCHO} width="2" height={ALTO} /> : null}
    </>
  );
}

function perdidas(cuadro: Cuadro) {
  const columnas = [cuadro.perdidas_por_motivo, cuadro.retiradas_por_motivo].flatMap((reparto) =>
    [...(reparto ?? [])].sort((a, b) => b.n - a.n).slice(0, 4),
  );
  if (columnas.length === 0) return null;
  const mayor = Math.max(...columnas.map(({ n }) => n));
  return columnas.map(({ motivo, n }, i) => (
    <rect
      key={`${i}-${motivo}`}
      x={10 + i * 17}
      y={ALTO - (n / mayor) * ALTO}
      width="8"
      height={(n / mayor) * ALTO}
      rx="4"
    />
  ));
}

function radar({ radar_quality: calidad }: Cuadro) {
  return calidad?.bandas?.map((banda, i) => {
    const alto = banda.precision != null ? Math.max(2, banda.precision * ALTO) : 2;
    return <rect key={banda.banda} x={8 + i * 35} y={ALTO - alto} width="32" height={alto} rx="1" />;
  });
}

function coste({ gasto_preventa: gasto }: Cuadro) {
  if (!gasto?.total_eur) return null;
  const partes = [gasto.ganadas_eur, gasto.perdidas_eur, gasto.sin_adjudicar_eur];
  return partes.map((parte, i) => {
    const antes = partes.slice(0, i).reduce((total, valor) => total + valor, 0);
    const ancho = (parte / gasto.total_eur) * ANCHO;
    return (
      <rect
        key={i}
        x={(antes / gasto.total_eur) * ANCHO}
        y="8"
        width={Math.max(0, ancho - 3)}
        height="28"
        rx="2"
        opacity={i === 0 ? 0.9 : 0.4}
      />
    );
  });
}

function cierres({ ganadas, cierres: total }: Cuadro) {
  // Diez por fila y tres filas; con más cierres, la misma proporción.
  const puntos = Math.min(total, 30);
  const llenos = total <= 30 ? ganadas : Math.round((ganadas / total) * 30);
  const arriba = ALTO / 2 - (Math.ceil(puntos / 10) - 1) * 7;
  return Array.from({ length: puntos }, (_, i) => (
    <circle
      key={i}
      cx={12 + (i % 10) * 14}
      cy={arriba + Math.floor(i / 10) * 14}
      r={i < llenos ? 4.5 : 3.75}
      {...(i < llenos ? {} : { fill: "none", stroke: "currentColor", strokeWidth: 1.5 })}
    />
  ));
}

export function Miniatura({ capa, cuadro, corte }: { capa: Capa; cuadro: Cuadro; corte: Corte | undefined }) {
  const dibujo: Record<Capa, () => ReactNode> = {
    previsto: () => previsto(cuadro),
    donde: () => donde(corte),
    perdidas: () => perdidas(cuadro),
    radar: () => radar(cuadro),
    coste: () => coste(cuadro),
    cierres: () => cierres(cuadro),
  };
  return (
    <svg viewBox={`0 0 ${ANCHO} ${ALTO}`} width={ANCHO} height={ALTO} fill="currentColor">
      {dibujo[capa]()}
    </svg>
  );
}
