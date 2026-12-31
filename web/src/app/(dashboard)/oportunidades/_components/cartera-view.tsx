"use client";

/**
 * «Contratos» — lo ganado que sigue en ejecución (F4.3), `?vista=cartera` de
 * Oportunidades. El `?vista=cartera` viejo de `/mi-pipeline` reenvía aquí con su
 * ámbito.
 *
 * Contesta hasta cuándo dura cada contrato y a qué obliga. Arriba, un eje de
 * tiempo con una barra por contrato y la ventana en la que se espera el nuevo
 * concurso, que es una estimación y se dibuja y se dice como tal. Debajo, la
 * ficha del elegido y sus obligaciones; en móvil la ficha se abre dentro de su
 * contrato.
 *
 * «Preparar renovación» crea la oportunidad del nuevo concurso enlazada al
 * contrato (`POST /pursuits/cartera/{id}/renovacion`) y pide su expediente: el
 * del contrato vigente ya tiene la suya, la ganada.
 */
import * as React from "react";
import { useSearchParams } from "next/navigation";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Recuadro } from "@/components/layout/banda";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { type CarteraResumen, useCartera, useCarteraResumen } from "@/hooks/use-cartera";
import { useMediaQuery } from "@/hooks/use-media-query";
import { registrarEvento } from "@/lib/analytics";
import type { ContratoCartera } from "@/lib/cartera";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { diaISO } from "@/lib/utils";
import { cabeceraContratos, type Eje, ejeDeMeses, ordenarContratos } from "../_lib/contratos";
import { ContratosAncho } from "./cartera/contratos-ancho";
import { ContratosEstrecho } from "./cartera/contratos-estrecho";
import { ObligacionesHoja } from "./cartera/obligaciones-hoja";

/** Lo que la pantalla enseñará de cada contrato, para cuando aún no hay ninguno. */
const LO_QUE_HABRA = [
  { titulo: "Cuánto dura", descripcion: "Una barra por contrato, de su inicio a su fin." },
  { titulo: "Nuevo concurso", descripcion: "Entre qué fechas saldría de nuevo. Es una estimación." },
  { titulo: "Obligaciones", descripcion: "A qué te comprometiste y si está al día." },
];

/** Abre la hoja de obligaciones de un contrato, o la cierra con `null`. */
function abrirObligaciones(pursuitId: number | null) {
  const query = queryActual();
  if (pursuitId == null) query.delete("obligaciones");
  else query.set("obligaciones", String(pursuitId));
  reemplazarQuery(query);
}

/** Lo que las dos disposiciones pintan, resuelto una vez. */
export interface DatosContratos {
  contratos: ContratoCartera[];
  hoy: string;
  eje: Eje;
  importeMayor: number;
  cabecera: ReturnType<typeof cabeceraContratos>;
  resumen: CarteraResumen | undefined;
  recargarResumen: () => void;
  elegido: ContratoCartera | undefined;
  elegir: (id: number | null) => void;
  abrirObligaciones: (pursuitId: number | null) => void;
}

export default function CarteraView() {
  const { data, isPending, error, refetch } = useCartera();
  const resumen = useCarteraResumen();
  const params = useSearchParams();
  const ancho = useMediaQuery("(min-width: 80rem)");
  // Por id y no por objeto: un refetch no deja la ficha pintando una copia
  // vieja. `undefined`, sin tocar todavía; `null`, cerrada a propósito en móvil.
  const [elegidoId, setElegidoId] = React.useState<number | null | undefined>(undefined);

  const registrado = React.useRef(false);
  React.useEffect(() => {
    if (registrado.current) return;
    registrado.current = true;
    const origen = params.get("origen");
    registrarEvento("cartera_abierta", {
      origen: origen === "alerta" || origen === "rail" ? origen : "conmutador",
    });
  }, [params]);

  if (error) {
    return (
      <div className="h-full overflow-y-auto">
        <Recuadro>
          <PanelError
            variant="inline"
            title="No se pudieron cargar los contratos"
            error={error}
            onRetry={() => void refetch()}
          />
        </Recuadro>
      </div>
    );
  }
  // El resumen solo se espera hasta su primer fallo: la lista ya sirve sin él.
  if (isPending || (resumen.isPending && !resumen.failureCount)) return <VistaMarcoEsqueleto />;

  if (!data?.length) {
    return (
      <div className="h-full overflow-y-auto">
        <Recuadro>
          <PanelEmpty
            size="pagina"
            title="Todavía no hay contratos"
            hint="El contrato de cada oportunidad ganada aparecerá aquí."
            muestra={LO_QUE_HABRA}
          />
        </Recuadro>
      </div>
    );
  }

  const hoy = diaISO();
  const contratos = ordenarContratos(data, hoy);
  // A la hoja también se llega desde la agenda, con el contrato en la URL.
  const enHoja = contratos.find(({ pursuit_id }) => String(pursuit_id) === params.get("obligaciones"));
  const elegido = contratos.find(({ id }) => id === elegidoId);
  const datos: DatosContratos = {
    contratos,
    hoy,
    eje: ejeDeMeses(hoy),
    importeMayor: Math.max(0, ...contratos.map(({ importe_adjudicado }) => importe_adjudicado ?? 0)),
    cabecera: cabeceraContratos(resumen.data?.contratos_vivos ?? null, contratos, hoy),
    resumen: resumen.data,
    recargarResumen: () => void resumen.refetch(),
    // En ancho la ficha está siempre; en móvil se puede cerrar.
    elegido: elegido ?? (elegidoId === null && !ancho ? undefined : (enHoja ?? contratos[0])),
    elegir: setElegidoId,
    abrirObligaciones,
  };

  return (
    <div className="h-full overflow-y-auto">
      {ancho ? <ContratosAncho datos={datos} /> : <ContratosEstrecho datos={datos} />}
      {enHoja ? (
        <ObligacionesHoja
          key={enHoja.id}
          carteraId={enHoja.id}
          titulo={enHoja.titulo ?? enHoja.licitacion_id}
          onCerrar={() => {
            // Quien llegó por la URL sigue en su contrato, no en el primero de la lista.
            setElegidoId(enHoja.id);
            abrirObligaciones(null);
          }}
        />
      ) : null}
    </div>
  );
}
