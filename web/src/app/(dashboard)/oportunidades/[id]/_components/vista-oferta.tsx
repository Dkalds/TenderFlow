"use client";

import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { GuionOfertaPanel } from "@/components/pliego/guion-oferta";
import { AdjuntosPanel } from "@/components/pursuits/adjuntos-panel";
import { idDeDocumento } from "@/components/pursuits/kit-fila";
import { KitPresentacionPanel } from "@/components/pursuits/kit-presentacion";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { resumenKit, usePursuitKit } from "@/hooks/use-pursuit-kit";
import { faltaPresentar } from "@/hooks/use-pursuits";
import { llevarA } from "@/lib/llevar-a";
import { cn } from "@/lib/utils";
import { columnasDe, fraseDeOferta, perfilDeDias } from "../_lib/dias-oferta";
import { perfilDe } from "../_lib/rio-ficha";
import { AntesDePresentar } from "./antes-de-presentar";
import { DiasEnVertical, DibujoDias, Puerto, type Dias } from "./dibujo-dias";
import { DOS_COLUMNAS, Detalle, Escena, FranjaRio } from "./escena";
import { useFicha } from "./ficha-contexto";
import { RevisarDocumento } from "./revisar-documento";
import { RevisionOferta } from "./revision-oferta";

/** Entregada, ya no hay días que contar: el agua sigue su curso. */
const ENTREGADA = perfilDe(() => 30);

/** Qué hay que presentar, qué falta y en qué día toca cada cosa. */
export function VistaOferta() {
  const { pursuit, abiertas, alternar, abrir, salida } = useFicha();
  const kit = usePursuitKit(pursuit.id).data;
  const pendiente = faltaPresentar(pursuit.status);
  const documentos = (kit?.items ?? []).map(({ clave, nombre, listo, tarea_vence }) => ({
    clave,
    nombre,
    listo,
    vence: tarea_vence?.slice(0, 10) ?? null,
  }));
  const columnas = pendiente ? columnasDe({ cierre: pursuit.tender_deadline, documentos }) : [];
  const resumen = kit && { ...resumenKit(kit), estado_ficha: kit.estado_ficha };
  const dias: Dias = {
    columnas,
    sinFecha: documentos.filter(({ listo, vence }) => !listo && !vence).length,
    hora: plazoVisual(pursuit.tender_deadline)?.hora ?? null,
    ir: (documento) => llevarA(documento ? idDeDocumento(pursuit.id, documento.clave) : "ficha-kit"),
  };
  const perfil = pendiente ? perfilDeDias(columnas) : ENTREGADA;
  const hayDias = columnas.length > 0;
  const { accion } = salida.salida;
  const editable = usePuedeEscribir();
  const todoListo = resumen != null && resumen.total > 0 && resumen.listos === resumen.total;

  return (
    <>
      <Escena
        frase={fraseDeOferta(pursuit, resumen, columnas)}
        sub={
          hayDias
            ? `El río se estrecha en fin de semana${columnas.some(({ dias: n }) => n > 1) ? " y cada tramo junta varios días" : ""}. Los festivos no están descontados.`
            : undefined
        }
        acciones={
          editable && pursuit.status === "preparing" && todoListo && accion ? (
            <Button type="button" onClick={() => abrir("presentar")}>
              {accion.etiqueta}
            </Button>
          ) : undefined
        }
        perfil={perfil}
        agua={hayDias ? <Puerto /> : undefined}
        dibujo={hayDias ? <DibujoDias {...dias} /> : undefined}
        rotulado
        tableta={
          hayDias ? (
            <FranjaRio perfil={perfil} agua={<Puerto />} entera>
              <DibujoDias {...dias} />
            </FranjaRio>
          ) : undefined
        }
        estrecho={hayDias ? <DiasEnVertical {...dias} /> : undefined}
      />
      <Detalle>
        {/* La segunda fila se lleva lo que sobre: con el kit vacío no queda hueco bajo él. */}
        <div className={cn(DOS_COLUMNAS, "xl:grid-rows-[auto_1fr]")}>
          <KitPresentacionPanel pursuitId={pursuit.id} organizationId={pursuit.organization_id} />
          <div className="flex min-w-0 flex-col gap-4 xl:row-span-2">
            <AntesDePresentar />
            <AdjuntosPanel pursuitId={pursuit.id} />
          </div>
          <div className="flex min-w-0 flex-col gap-4">
            <div className={SUPERFICIE_PANEL}>
              <RevisarDocumento
                pursuit={pursuit}
                abierta={abiertas.documento}
                onAlternar={(abierta) => alternar("documento", abierta)}
              />
            </div>
            <div id="ficha-entrega" tabIndex={-1} className={cn(SUPERFICIE_PANEL, "outline-none")}>
              <RevisionOferta
                pursuit={pursuit}
                abierta={abiertas.entrega}
                onAlternar={(abierta) => alternar("entrega", abierta)}
              />
            </div>
            <GuionOfertaPanel
              licitacionId={pursuit.licitacion_id}
              className={cn(SUPERFICIE_PANEL, "px-4 py-4 md:px-5")}
            />
          </div>
        </div>
      </Detalle>
    </>
  );
}
