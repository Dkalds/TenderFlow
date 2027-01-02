"use client";

/**
 * Pestaña «Vigilancia»: qué se vigila, qué ha entrado y qué hacer con ello.
 *
 * De arriba abajo: la frase y el faro con las reglas, lo que toca mirar ahora,
 * todo lo que hay abierto y lo que vence. Pulsar una regla deja todo eso en lo
 * suyo y abre su ficha.
 */

import dynamic from "next/dynamic";
import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ArrowLeft, Plus } from "lucide-react";
import { Recuadro } from "@/components/layout/banda";
import { PanelError } from "@/components/console/panel";
import { MARCO } from "@/components/layout/marco";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { Button } from "@/components/ui/button";
import { memoriaDeDibujo } from "@/hooks/use-valores-animados";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { cn, formatNumber } from "@/lib/utils";
import type { MiWatchlistState } from "../_hooks/use-mi-watchlist";
import { MAX_POR_REGLA } from "../_hooks/use-resultados-combinados";
import { useVigilancia } from "../_hooks/use-vigilancia";
import { nombreDeRegla, ruleToBody } from "../_hooks/use-watchlist-rules";
import type { ApiRule } from "../_hooks/watchlist-rule-types";
import { cuantasDe, fraseDeVigilancia, origenDe, textoDeVigilancia } from "../_lib/vigilancia";
import { BandaFaro, COLUMNA_PLACAS } from "./faro/banda-faro";
import { idDePlaca, PlacaRegla, PlacaSugerida } from "./faro/placa-regla";
import { LoQueSigues } from "./lo-que-sigues";
import { NuevaReglaCard } from "./nueva-regla-card";
import { ParaQueSirve } from "./para-que-sirve";
import { ReglaCard } from "./regla-card";
import { Repaso } from "./repaso";
import { ResultadosCombinados } from "./resultados-combinados";

const Horizonte = dynamic(() => import("./horizonte").then((m) => m.Horizonte), { ssr: false });
const NuevaPorFrase = dynamic(() => import("./nueva-por-frase").then((m) => m.NuevaPorFrase), {
  ssr: false,
  loading: VistaMarcoEsqueleto,
});

const CUERPO = "space-y-6 px-4 pt-5 pb-8 md:px-6";

// Fuera del componente: con otra identidad en cada pintada, React las volvería a llamar.
const enfocar = (nodo: HTMLElement | null) => nodo?.focus();
const traerALaVista = (nodo: HTMLElement | null) => nodo?.scrollIntoView?.({ block: "nearest" });

export function Vigilancia({ w }: { w: MiWatchlistState }) {
  const { rules, sugeridas } = w;
  const v = useVigilancia(w);
  const [alta, setAlta] = useState<"sin-abrir" | "abierta" | "cerrada">("sin-abrir");
  const [encendiendo, setEncendiendo] = useState(false);
  // Entre la regla que se escribe y todas: el abanico se abre al encenderla.
  const [faro] = useState(memoriaDeDibujo);
  const repaso = useRef<HTMLElement>(null);

  if (w.rulesError && !rules)
    return (
      <Recuadro>
        <PanelError title="No se pudieron cargar tus reglas" error={w.rulesError} onRetry={w.refetchRules} />
      </Recuadro>
    );
  if (!rules) return <VistaMarcoEsqueleto />;

  const primerDia = rules.length === 0;
  if (alta === "abierta" || (primerDia && sugeridas.length === 0 && !w.formOpen))
    return (
      <NuevaPorFrase
        catalogos={w.catalogos}
        onEncender={async (body, ruido) => {
          const creada = await w.encender([body], ruido);
          if (creada) setAlta("cerrada");
          return creada;
        }}
        onMasCriterios={(prefill) => {
          // Y no «cerrada»: el foco es del formulario hasta que se cierre.
          setAlta("sin-abrir");
          w.setFormOpen(true);
          if (!prefill) return;
          // La página se vuelve a montar con lo entendido puesto en el formulario.
          const query = queryActual();
          query.set("prefill", prefill);
          reemplazarQuery(query);
        }}
        onCancelar={alta === "abierta" ? () => setAlta("cerrada") : undefined}
        enfocada={alta !== "sin-abrir"}
        faro={faro}
      >
        {primerDia && (
          <div className="space-y-6">
            <LoQueSigues onVer={() => w.setTab("favoritos")} />
            <ParaQueSirve />
          </div>
        )}
      </NuevaPorFrase>
    );

  const sabido = !v.cargando && !w.matchesError;
  // Con una regla sin responder no se cuenta: lo suyo saldría como cero.
  const contado = sabido && w.reglasSinRespuesta === 0;
  const esperan = contado ? v.nuevas.length : null;
  const { enFoco } = v;
  const propias = rules.filter((regla) => regla.visibility !== "organization" || regla.equipo?.propia);
  const unicaActiva = propias.filter((regla) => regla.active).length === 1;

  /** Pone esa licitación —o la primera que espera— sobre la mesa y lleva hasta ella. */
  const mirar = (id?: string) => {
    flushSync(() => {
      // El punto pulsado puede ser de otra regla que la que se mira a solas.
      if (!v.visibles.some((r) => r.id_externo === id)) v.enfocar(null);
      if (id) v.elegir(id);
    });
    repaso.current?.focus({ preventScroll: true });
    traerALaVista(repaso.current);
  };
  const encender = async (cuales: ApiRule[]) => {
    setEncendiendo(true);
    setAlta("sin-abrir");
    await w.encender(cuales.map((regla) => ruleToBody(regla, { nombre: nombreDeRegla(regla) ?? null, active: true })));
    setEncendiendo(false);
    // El botón pulsado ya no está: el foco pasa a «Nueva regla».
    setAlta("cerrada");
  };
  const placa = (regla: ApiRule) => (
    <PlacaRegla
      key={regla.id}
      regla={regla}
      pendientes={contado ? cuantasDe(v.nuevas, regla) : 0}
      enFoco={enFoco?.id === regla.id}
      holgada={v.haces.length <= 4}
      onEnfocar={() => v.enfocar(enFoco?.id === regla.id ? null : regla.id)}
      onCambiar={w.updateRule}
    />
  );

  return (
    <div className="h-full overflow-y-auto">
      <BandaFaro
        frase={fraseDeVigilancia(rules, esperan)}
        texto={textoDeVigilancia(rules)}
        haces={v.haces}
        memoria={faro}
        onElegir={mirar}
        acciones={
          <>
            {primerDia && v.ofrecidas.length > 0 && (
              <Button disabled={encendiendo} onClick={() => void encender(v.ofrecidas)}>
                {v.ofrecidas.length === 1
                  ? "Encender la de tu ámbito"
                  : `Encender las ${v.ofrecidas.length} de tu ámbito`}
              </Button>
            )}
            {Boolean(esperan) && (
              <Button onClick={() => mirar()}>
                {esperan === 1 ? "Mirarla" : `Repasar las ${formatNumber(esperan!)}`}
              </Button>
            )}
            <Button
              ref={alta === "cerrada" ? enfocar : undefined}
              variant={primerDia || esperan ? "outline" : "default"}
              onClick={() => setAlta("abierta")}
            >
              <Plus aria-hidden="true" />
              {primerDia ? "Escribir la mía" : "Nueva regla"}
            </Button>
          </>
        }
      >
        <ul aria-label="Tus reglas" className={COLUMNA_PLACAS}>
          {v.delFaro.map(placa)}
          {v.ofrecidas.map((regla, i) => (
            <PlacaSugerida
              key={i}
              regla={regla}
              holgada={v.haces.length <= 4}
              disabled={encendiendo}
              onEncender={() => void encender([regla])}
            />
          ))}
        </ul>
      </BandaFaro>
      {v.aparte.length > 0 && (
        <ul
          aria-label="Más reglas"
          className={cn(
            MARCO,
            "border-rail-line grid gap-x-8 gap-y-3 px-4 pb-4 sm:grid-cols-2 md:px-7 lg:grid-cols-3 xl:grid-cols-4 xl:border-t xl:pt-3",
          )}
        >
          {v.aparte.map(placa)}
        </ul>
      )}

      <div className={CUERPO}>
        {!enFoco && !w.formOpen && <LoQueSigues onVer={() => w.setTab("favoritos")} />}
        {w.formOpen && (
          <NuevaReglaCard
            form={w.nueva}
            ccaaList={w.ccaaList}
            tecnologiaList={w.tecnologiaList}
            catalogos={w.catalogos}
            onCerrar={() => {
              w.setFormOpen(false);
              setAlta("cerrada");
            }}
          />
        )}
        {primerDia && <ParaQueSirve />}
        {enFoco && (
          // La `key` deja atrás la confirmación de borrar que otra regla tuviera a medias.
          <div key={enFoco.id} ref={traerALaVista} className="scroll-mb-4">
            <Button
              variant="ghost"
              size="sm"
              className="mb-2 -ml-2"
              onClick={() => {
                // Este botón se va con la ficha: el foco vuelve a la placa de la regla.
                document.getElementById(idDePlaca(enFoco.id))?.focus();
                v.enfocar(null);
              }}
            >
              <ArrowLeft aria-hidden="true" />
              Todas las reglas
            </Button>
            <ReglaCard
              rule={enFoco}
              catalogos={w.catalogos}
              ultimaActiva={enFoco.active && unicaActiva}
              onUpdate={w.updateRule}
              onEdit={w.setEditingRule}
              onDelete={(id) => {
                setAlta("sin-abrir");
                // La ficha se va con la regla: el foco pasa a «Nueva regla».
                w.deleteRule(id, () => setAlta("cerrada"));
              }}
            />
          </div>
        )}
        {(enFoco ? enFoco.active : w.activeRules.length > 0) && (
          <>
            {/* Con todo descartado sigue: es quien recoge el foco del último botón. */}
            {sabido && (enFoco || v.visibles.length > 0 || v.descartadas > 0) && (
              <Repaso
                key={`repaso-${enFoco?.id}`}
                ref={repaso}
                discreto={Boolean(enFoco) || !contado}
                elegida={v.elegida}
                cola={v.cola}
                origen={origenDe(w.activeRules)}
                enJuego={v.enJuego}
                onElegir={v.elegir}
                onVigilarMas={() => setAlta("abierta")}
              />
            )}
            <ResultadosCombinados
              // Otra regla, otra lista: vuelve a su primera página.
              key={enFoco?.id}
              combined={w.combined && v.visibles}
              reglas={w.activeRules}
              soloDe={enFoco ? (nombreDeRegla(enFoco) ?? "Esta regla") : undefined}
              enJuego={v.enJuego}
              descartadas={v.descartadas}
              loading={w.matchesLoading}
              error={w.matchesError}
              sinRespuesta={w.reglasSinRespuesta}
              recortada={enFoco ? (enFoco.match_count ?? 0) > MAX_POR_REGLA : w.resultadosRecortados}
              onRetry={w.refetchMatches}
            />
          </>
        )}
        {!enFoco && !primerDia && <Horizonte />}
      </div>
    </div>
  );
}
