"use client";

/**
 * Mi perfil — cómo se puntúan las oportunidades para este usuario.
 *
 * El estado y las llamadas viven en `_hooks/use-perfil-scoring.ts`; cada bloque
 * del formulario, en `_components/`. Aquí queda el orden de la página: primero
 * qué te interesa, después cuánto pesa cada criterio —el orden en que lo
 * promete el menú—, y al lado, cómo quedaría el Radar con lo que hay en
 * pantalla.
 *
 * Solo hay un formulario y una barra de guardado. Los ajustes de la
 * organización (tecnologías, informe semanal) están en Equipo › Organización y
 * los datos de la cuenta, en Ajustes: cada uno guardaba por su lado y esta
 * página acababa con cuatro botones de guardar.
 *
 * El esqueleto va **dentro** de `SpaceShell` y es el mismo que pinta el
 * `loading.tsx` de la ruta: con él fuera, la cabecera del espacio aparecía, se
 * iba mientras llegaba el perfil y volvía.
 */

import { AvisoCambiosSinGuardar } from "@/components/aviso-cambios-sin-guardar";
import { Aviso, EnlaceIr, PanelError } from "@/components/console/panel";
import { SpaceShell } from "@/components/layout/space-shell";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { formatDateTime } from "@/lib/utils";
import { cuerpoDePerfil, usePerfilScoring } from "./_hooks/use-perfil-scoring";
import { useVistaPrevia } from "./_hooks/use-vista-previa";
import { AmbitoOrganizacion } from "./_components/ambito-organizacion";
import { AmbitoPerfilCard } from "./_components/ambito-perfil-card";
import { CpvsInteresCard, KeywordsAfinidadCard } from "./_components/afinidad-cards";
import { BarraGuardado } from "./_components/barra-guardado";
import { PerfilEsqueleto } from "./_components/perfil-esqueleto";
import { PesosPropuestosCard } from "./_components/pesos-propuestos-card";
import { PesosScoringCard } from "./_components/pesos-scoring-card";
import { RangoImporteCard } from "./_components/rango-importe-card";
import { VistaPreviaCard } from "./_components/vista-previa-card";

/** Título de una de las dos mitades del formulario. */
function TituloSeccion({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <h2 id={id} className="font-display text-tf-title font-semibold">
      {children}
    </h2>
  );
}

export default function MiPerfilPage() {
  const perfil = usePerfilScoring();
  const { data, saveMut, deleteMut } = perfil;
  const catalogoCpv = useMetaFilters().data?.cpv_nombres ?? [];
  const previa = useVistaPrevia(cuerpoDePerfil(perfil.valores, perfil.organizationId), {
    enabled: data !== undefined && perfil.weightsValid,
  });

  if (perfil.isLoading) {
    return (
      <SpaceShell spaceKey="mi-perfil">
        <PerfilEsqueleto />
      </SpaceShell>
    );
  }

  if (perfil.errorDeCarga && data === undefined) {
    return (
      <SpaceShell spaceKey="mi-perfil">
        <PanelError title="No se pudo cargar tu perfil" error={perfil.errorDeCarga} onRetry={perfil.reintentarCarga} />
      </SpaceShell>
    );
  }

  // Guardar reemplaza el perfil entero: sobre uno desactualizado desharía lo
  // último que se guardó, p. ej. los pesos de una propuesta recién aplicada.
  const motivoBloqueo = perfil.errorDeCarga
    ? "Vuelve a cargar tu perfil para poder guardar."
    : perfil.weightsValid
      ? null
      : (perfil.weights.afinidad ?? 0) >= 100
        ? "La afinidad no puede quedarse con los 100 puntos: deja algo a otra dimensión."
        : "Los pesos deben sumar 100 para guardar.";

  return (
    <SpaceShell spaceKey="mi-perfil">
      <AvisoCambiosSinGuardar activo={perfil.dirty} />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,42rem)_minmax(0,1fr)] xl:items-start">
        <div className="space-y-8">
          <p className="text-tf-body text-muted-foreground text-pretty">
            Decide cómo se puntúan las oportunidades en Resumen, Radar, Licitaciones y Mercado, por separado en cada
            organización. Las alertas por banda y las fichas de órgano usan la puntuación general.
            {perfil.hasProfile && data?.updated_at && ` Guardado el ${formatDateTime(data.updated_at)}.`}
          </p>

          {perfil.errorDeCarga && (
            <PanelError
              title="No se pudo actualizar tu perfil"
              error={perfil.errorDeCarga}
              message="Lo que ves puede no ser lo último que guardaste. Al reintentar se carga lo guardado, y los cambios sin guardar pueden perderse."
              onRetry={perfil.reintentarCarga}
            />
          )}

          {/* Arriba, antes del primer campo: una etiqueta de «heredado» al final
              de la página no contaba que todo lo de encima era de otra persona,
              ni que guardar crea un perfil nuevo en vez de editar el del equipo. */}
          {perfil.inherited && (
            <Aviso tone="info" role="note" title="Estás usando el perfil compartido de tu organización">
              Lo que ves aquí lo configuró otra persona. Al guardar creas tu propio perfil, privado salvo que lo
              compartas; el de la organización no cambia.
            </Aviso>
          )}

          <section aria-labelledby="mp-intereses" className="space-y-4">
            <TituloSeccion id="mp-intereses">Qué te interesa</TituloSeccion>
            <KeywordsAfinidadCard
              keywords={perfil.keywords}
              kwInput={perfil.kwInput}
              onKwInputChange={perfil.setKwInput}
              onAdd={perfil.addKeyword}
              onRemove={perfil.removeKeyword}
            />
            <CpvsInteresCard
              cpvs={perfil.cpvs}
              cpvInput={perfil.cpvInput}
              onCpvInputChange={perfil.setCpvInput}
              onAdd={perfil.addCpv}
              onRemove={perfil.removeCpv}
              error={perfil.errores.cpvs}
              catalogo={catalogoCpv}
            />
            <RangoImporteCard
              importeMin={perfil.importeMin}
              importeMax={perfil.importeMax}
              onImporteMinChange={perfil.setImporteMin}
              onImporteMaxChange={perfil.setImporteMax}
              errores={perfil.errores}
            />
          </section>

          <section aria-labelledby="mp-pesos" className="space-y-4">
            <TituloSeccion id="mp-pesos">Cuánto pesa cada criterio</TituloSeccion>
            <PesosScoringCard
              weights={perfil.weights}
              onWeightsChange={perfil.setWeights}
              onWeightChange={perfil.handleWeightChange}
              onReset={perfil.handleResetWeights}
            />
            {/* Pegada a los sliders que propone cambiar: leerla en otro sitio
                obligaría a recordar los seis números de arriba. */}
            <PesosPropuestosCard bloqueada={perfil.dirty} />
          </section>

          <section aria-labelledby="mp-ambito" className="space-y-4">
            <TituloSeccion id="mp-ambito">Quién lo usa</TituloSeccion>
            <AmbitoPerfilCard
              shared={perfil.sharedWithOrganization}
              onSharedChange={perfil.setSharedWithOrganization}
            />
            <AmbitoOrganizacion />
            <p className="text-tf-meta text-muted-foreground">
              <EnlaceIr href="/ajustes?vista=privacidad">
                Exportar o eliminar tus datos, en Ajustes › Privacidad
              </EnlaceIr>
            </p>
          </section>

          <BarraGuardado
            dirty={perfil.dirty}
            motivoBloqueo={motivoBloqueo}
            guardando={saveMut.isPending}
            onGuardar={perfil.guardar}
            onDescartar={perfil.descartar}
            puedeEliminar={perfil.hasProfile && !perfil.inherited}
            compartido={data?.visibility === "organization"}
            eliminando={deleteMut.isPending}
            onEliminar={() => deleteMut.mutate()}
          />
        </div>

        <aside aria-label="Vista previa del Radar" className="xl:sticky xl:top-0">
          <VistaPreviaCard
            previa={previa.data}
            cargando={previa.cargando}
            desfasada={previa.desfasada}
            error={previa.error}
            onRetry={() => void previa.refetch()}
            conCambios={perfil.dirty}
            disponible={perfil.weightsValid}
          />
        </aside>
      </div>
    </SpaceShell>
  );
}
