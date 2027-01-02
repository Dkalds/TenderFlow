"use client";

/**
 * Qué busco: lo que haces, dónde y por cuánto, con lo que eso trae hoy.
 *
 * Todo lo que se cambia vive en el formulario de la página y se ve en el mar al
 * momento, antes de guardarlo.
 */

import { useRef, useState } from "react";
import { Aviso, Panel, PanelError } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { AYUDA_CAMPO, ETIQUETA_CAMPO } from "@/components/ui/field";
import { Switch } from "@/components/ui/switch";
import { useAmbitoEquipo } from "@/hooks/use-ambito-equipo";
import { cn, formatNumber } from "@/lib/utils";
import { useAvisarme } from "../../_hooks/use-encaje";
import type { Perfil } from "../../_hooks/use-perfil-scoring";
import type { VistaPrevia } from "../../_hooks/use-vista-previa";
import type { Arreglo, Hallazgo } from "../../_lib/textos";
import { AmbitoOrganizacion } from "../ambito-organizacion";
import { PesosPropuestosCard } from "../pesos-propuestos-card";
import { Buscador } from "./buscador";
import { Chequeo } from "./chequeo";
import { Donde } from "./donde";
import { EliminarPerfil } from "./eliminar-perfil";
import { Ficha } from "./ficha";
import { LoQueHaces, LoQueNoQuieresVer } from "./intereses";
import { Mar, RangoDeImporte } from "./mar";
import { QuePesaMas } from "./pesos";
import { Primeras } from "./primeras";

export function QueBuscoView({ perfil, previa }: { perfil: Perfil; previa: VistaPrevia }) {
  const [elegida, setElegida] = useState<string | null>(null);
  const cuerpo = useRef<HTMLDivElement>(null);
  /** Desde dónde se abrió la ficha: ahí vuelve el foco al cerrarla. */
  const abridor = useRef<Element | null>(null);
  const { avisadas, avisarme } = useAvisarme();
  const { valores, data } = perfil;
  const cifras = previa.data;
  const ambito = useAmbitoEquipo();

  const elegir = (licitacionId: string) => {
    const { activeElement } = document;
    abridor.current = activeElement === document.body ? null : activeElement;
    setElegida(licitacionId);
    const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    cuerpo.current?.scrollTo({ top: 0, behavior: reducido ? "auto" : "smooth" });
  };

  const cerrar = () => {
    setElegida(null);
    // Un resultado del buscador ya no está, y a un punto del mar no se llega con el teclado: al principio de la vista.
    const vuelta = abridor.current?.isConnected ? (abridor.current as HTMLElement) : cuerpo.current;
    abridor.current = null;
    vuelta?.focus({ preventScroll: true });
  };

  const arreglar = ({ campo, valor }: Arreglo) => {
    switch (campo) {
      case "palabra":
        return perfil.anadirIntereses({ palabras: [String(valor)] });
      case "cpv":
        return perfil.anadirIntereses({ cpvs: [String(valor)] });
      case "ccaa":
        // La ficha tarda un instante en saber que ya está puesta: alternarla otra vez la quitaría.
        return valores.ccaa.includes(String(valor)) ? undefined : perfil.alternarCcaa(String(valor));
      case "excluida":
        return perfil.volverAVer(String(valor));
      default:
        return perfil.cambiar({ [campo]: valor });
    }
  };

  const afinar = (h: Hallazgo) => {
    if (h.codigo === "palabra_amplia") perfil.quitarPalabra(h.termino);
    else if (h.codigo === "importe_max_corto") perfil.cambiar({ importe_max: h.subir_a ?? null });
    else avisarme(h.termino);
  };

  return (
    <div ref={cuerpo} tabIndex={-1} className="h-full overflow-y-auto outline-none">
      <div className="relative">
        <div className={MARCO}>
          <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-4 px-4 pt-5 pb-6 md:px-7">
            <div className="min-w-0 flex-[1_1_20rem]">
              <FraseBanda
                primera={
                  cifras
                    ? `${formatNumber(cifras.para_ti)} ${cifras.para_ti === 1 ? "es" : "son"} para ti.`
                    : previa.error
                      ? "Lo que buscas."
                      : "Buscando lo tuyo."
                }
                segunda={
                  cifras
                    ? `De ${formatNumber(cifras.total_scored)} por revisar${ambito ? " en el ámbito de tu equipo" : ""}.`
                    : null
                }
              />
              <p className="text-tf-body text-rail-foreground mt-3 max-w-[66ch] text-pretty">
                Cada punto es una licitación: cuanto más honda, más puntúa. Las claras encajan contigo.
              </p>
              {ambito && (
                <div className="mt-2 max-w-[66ch]">
                  <AmbitoOrganizacion ambito={ambito} />
                </div>
              )}
            </div>
            <Buscador onElegir={elegir} />
          </div>
          <Mar previa={cifras} rango={valores} elegida={elegida} onElegir={setElegida} />
        </div>
        {elegida && (
          <div className="max-md:bg-rail max-md:p-4">
            <Ficha
              licitacionId={elegida}
              importe={cifras?.puntos?.find((punto) => punto.id_externo === elegida)?.importe ?? null}
              cuerpo={previa.cuerpo}
              onArreglar={arreglar}
              onCerrar={cerrar}
            />
          </div>
        )}
      </div>
      <div className={cn(MARCO, "px-4 pt-1 pb-8 md:px-7")}>
        <RangoDeImporte rango={valores} onCambio={(rango) => perfil.cambiar(rango)} />
      </div>

      <div className="space-y-3 px-4 py-4 md:px-6">
        {perfil.errorDeCarga && (
          <PanelError
            title="No se pudo actualizar tu perfil"
            error={perfil.errorDeCarga}
            message="Lo que ves puede no ser lo último que guardaste. Al reintentar se carga, y tus cambios sin guardar siguen aquí."
            onRetry={perfil.reintentarCarga}
          />
        )}
        {perfil.inherited && (
          <Aviso tone="info" role="note" title="Estás usando el perfil compartido de tu organización">
            Lo que ves aquí lo configuró otra persona. Al guardar creas tu propio perfil, privado salvo que lo
            compartas; el de la organización no cambia.
          </Aviso>
        )}
        {/* Sin ninguna abierta que mirar no hay nada comprobado: «Todo en orden» sería falso. */}
        {cifras && cifras.total_scored > 0 && (
          <Chequeo hallazgos={cifras.chequeo ?? []} paraTi={cifras.para_ti} avisadas={avisadas} onArreglar={afinar} />
        )}
        <div className="grid items-start gap-3 lg:grid-cols-2 xl:grid-cols-[minmax(0,1.12fr)_minmax(0,1fr)_23rem]">
          <div className="min-w-0 space-y-3">
            <LoQueHaces perfil={perfil} previa={cifras} />
            <LoQueNoQuieresVer perfil={perfil} previa={cifras} />
          </div>
          <div className="min-w-0 space-y-3">
            <Donde perfil={perfil} previa={cifras} />
            <QuePesaMas perfil={perfil} />
          </div>
          <div className="min-w-0 space-y-3 lg:max-xl:col-span-2">
            <Primeras previa={previa} conCambios={perfil.dirty} elegida={elegida} onElegir={elegir} />
            <Panel>
              <div className="flex items-center justify-between gap-4">
                <label htmlFor="mp-compartir">
                  <span className={ETIQUETA_CAMPO}>Compartir con el equipo</span>
                  <span className={cn(AYUDA_CAMPO, "mt-0.5 block")}>
                    {valores.visibility === "organization" ? "Lo usa quien no tenga el suyo." : "Solo lo usas tú."}
                  </span>
                </label>
                <Switch
                  id="mp-compartir"
                  checked={valores.visibility === "organization"}
                  onCheckedChange={(si) => perfil.cambiar({ visibility: si ? "organization" : "private" })}
                />
              </div>
            </Panel>
            <PesosPropuestosCard bloqueada={perfil.dirty} />
          </div>
        </div>
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          {/* Si acota, ya está arriba, junto a la cuenta que recorta. */}
          {!ambito && <AmbitoOrganizacion ambito={ambito} />}
          {/* Con cambios pendientes, borrar se llevaría también lo que no se ha guardado. */}
          {perfil.hasProfile && !perfil.inherited && !perfil.dirty && (
            <EliminarPerfil
              compartido={data?.visibility === "organization"}
              eliminando={perfil.deleteMut.isPending}
              onEliminar={perfil.eliminar}
            />
          )}
        </div>
      </div>
    </div>
  );
}
