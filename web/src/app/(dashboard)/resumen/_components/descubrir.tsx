"use client";

import { useState } from "react";
import { useEmpresasList, type EmpresaRow } from "../../competencia/_hooks/use-maestro";
import { useDetalleQueries } from "../../detalle/_hooks/use-detalle-queries";
import { buildScoreMap } from "../../detalle/_hooks/detalle-table-model";
import { prefijoCpv } from "@/components/competitors/socios-ute";
import { EnlaceIr, PanelError, ROTULO_DATO } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { SeguirBoton } from "@/components/seguir-boton";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAdjudicacionesEmpresa } from "@/hooks/use-empresa-competencia";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import type { Schemas } from "@/lib/api-types";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, diaISO, formatFechaExpediente } from "@/lib/utils";
import { ImportarEmpresaBanda } from "./importar-empresa-banda";

const CAMPOS = ["tecnologia", "ccaa", "organo", "cpv", "q"] as const;
type Criterios = Partial<Record<(typeof CAMPOS)[number], string>>;
type Adjudicacion = Schemas["CompetitiveCompanyAwardDTO"];

function valores(valores: (string | null | undefined)[]) {
  return [...new Set(valores.map((valor) => valor?.trim() ?? "").filter((v) => v && v.length <= 200))];
}

function Seleccion({ criterios }: { criterios: Criterios }) {
  const [sinAlerta, setSinAlerta] = useState(false);
  const { data, error, refetch, scoring, isPlaceholderData } = useDetalleQueries({
    queryParams: { ...criterios, solo_abiertas: "true", cierre_desde: diaISO(), limit: "5" },
    detailId: null,
  });
  if (error) {
    return (
      <PanelError variant="inline" title="Error al buscar licitaciones" error={error} onRetry={() => void refetch()} />
    );
  }
  if (!data || isPlaceholderData) return <p role="status">Buscando licitaciones…</p>;

  const puntuaciones = buildScoreMap(scoring);
  const prefill = encodeURIComponent(JSON.stringify({ ...criterios, plazo_min_dias: "0" }));
  return (
    <div className="mt-3 space-y-2">
      {data.items.length > 0 ? (
        <>
          <p className="font-medium">Publicaciones recientes con cierre desde hoy. Sigue las que te interesen.</p>
          <ul>
            {data.items.map(({ id_externo: id, titulo, ...item }) => {
              const score = puntuaciones.get(id);
              return (
                <li key={id} className="border-divider-subtle flex items-center gap-2 border-t py-1.5">
                  <EnlaceFicha idExterno={id} className="hover:text-primary min-w-0 flex-1">
                    <span className="line-clamp-2 font-medium">
                      <TituloLicitacion titulo={titulo || id} />
                    </span>
                    <span className="text-muted-foreground block truncate">
                      {[
                        score && `Score ${score.score}`,
                        item.organo_contratacion,
                        item.fecha_limite && `Cierre: ${formatFechaExpediente(item.fecha_limite)}`,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </EnlaceFicha>
                  <SeguirBoton targetType="licitacion" targetId={id} etiqueta={titulo || id} />
                </li>
              );
            })}
          </ul>
        </>
      ) : (
        <p role="status">No hay licitaciones con estos filtros y cierre desde hoy. Prueba a quitar algún criterio.</p>
      )}
      {sinAlerta ? (
        <p role="status">No se ha creado ninguna alerta. Puedes configurarla en Mi Watchlist cuando quieras.</p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <span>¿Quieres avisos de nuevas licitaciones con estos filtros?</span>
          <EnlaceIr href={`/mi-watchlist?prefill=${prefill}`}>Elegir frecuencia y revisar la alerta</EnlaceIr>
          <Button type="button" variant="ghost" size="sm" onClick={() => setSinAlerta(true)}>
            Ahora no
          </Button>
        </div>
      )}
    </div>
  );
}

function CriteriosBusqueda({ historial = [] }: { historial?: Adjudicacion[] }) {
  const { data: catalogo } = useMetaFilters();
  const [criterios, setCriterios] = useState<Criterios>({});
  const [confirmados, setConfirmados] = useState<Criterios | null>(null);
  // Valores observados, no una estimación del perfil ni un ranking de la empresa.
  const sugerencias = {
    tecnologia: valores(historial.flatMap((fila) => fila.tecnologia?.split(",") ?? [])),
    ccaa: valores(historial.map((fila) => fila.ccaa)),
    organo: valores(historial.map((fila) => fila.organo_contratacion)),
    cpv: valores(historial.map((fila) => prefijoCpv(fila.cpv))),
    q: [],
  };
  const campos = {
    tecnologia: "Tecnología",
    ccaa: "Comunidad autónoma",
    organo: "Órgano",
    cpv: "CPV",
    q: "Palabra clave",
  };
  function cambiar(clave: keyof Criterios, valor: string) {
    setCriterios({ ...criterios, [clave]: valor });
    setConfirmados(null);
  }
  const filtros = Object.fromEntries(
    Object.entries(criterios)
      .map(([k, v]) => [k, v.trim()])
      .filter(([, v]) => v),
  );

  return (
    <>
      <form
        className="mt-2 flex flex-wrap items-end gap-2"
        onSubmit={(evento) => {
          evento.preventDefault();
          setConfirmados(filtros);
        }}
      >
        {CAMPOS.map((clave) => {
          const opciones = clave === "tecnologia" || clave === "ccaa" ? (catalogo?.[clave] ?? []) : [];
          return (
            <label key={clave} className="min-w-0 grow basis-40 space-y-1">
              <span className={ROTULO_DATO}>{campos[clave]}</span>
              {clave !== "tecnologia" && clave !== "ccaa" ? (
                <Input
                  maxLength={clave === "cpv" ? 8 : 200}
                  pattern={clave === "cpv" ? "[0-9]{2,8}" : undefined}
                  placeholder={clave === "cpv" ? "2 a 8 dígitos" : undefined}
                  value={criterios[clave] ?? ""}
                  onChange={(evento) => cambiar(clave, evento.target.value)}
                />
              ) : (
                <select
                  className="border-input bg-card text-campo h-9 w-full rounded-md border px-2"
                  value={criterios[clave] ?? ""}
                  onChange={(evento) => cambiar(clave, evento.target.value)}
                >
                  <option value="">Todas</option>
                  {[...new Set([...sugerencias[clave], ...opciones])].map((valor) => (
                    <option key={valor} value={valor}>
                      {clave === "tecnologia" ? nombreTecnologia(valor) : valor}
                    </option>
                  ))}
                </select>
              )}
            </label>
          );
        })}
        <Button type="submit" disabled={Object.keys(filtros).length === 0}>
          Ver licitaciones
        </Button>
      </form>
      {CAMPOS.some((clave) => sugerencias[clave].length > 0) ? (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span>Sugerencias de las adjudicaciones recientes:</span>
          {CAMPOS.map((clave) =>
            sugerencias[clave].slice(0, 3).map((valor) => (
              <Button
                key={`${clave}:${valor}`}
                type="button"
                size="xs"
                variant={criterios[clave] === valor ? "tinted" : "quiet"}
                aria-pressed={criterios[clave] === valor}
                onClick={() => cambiar(clave, criterios[clave] === valor ? "" : valor)}
                className="max-w-full"
              >
                <span className="truncate">
                  {clave === "cpv" && "CPV "}
                  {clave === "tecnologia" ? nombreTecnologia(valor) : valor}
                </span>
              </Button>
            )),
          )}
        </div>
      ) : historial.length ? (
        <p role="status">Las adjudicaciones recientes no aportan criterios. Elígelos a mano.</p>
      ) : null}
      {confirmados && <Seleccion criterios={confirmados} />}
    </>
  );
}

function DesdeEmpresa({ empresa }: { empresa: EmpresaRow }) {
  const consulta = useAdjudicacionesEmpresa(empresa.empresa_id, "limit=12&sort=fecha_desc");
  const items = consulta.data?.items;
  if (consulta.isPending) return <p role="status">Buscando adjudicaciones…</p>;
  return (
    <>
      {consulta.error ? (
        <PanelError
          variant="inline"
          title="No se pudo consultar el histórico. Puedes elegir los criterios a mano."
          error={consulta.error}
          onRetry={() => void consulta.refetch()}
        />
      ) : !items?.length ? (
        <p role="status">No hay adjudicaciones disponibles. Elige los criterios a mano.</p>
      ) : null}
      <ImportarEmpresaBanda empresa={empresa} historial={items ?? []} />
      <CriteriosBusqueda historial={items} />
    </>
  );
}

export default function Descubrir() {
  const [texto, setTexto] = useState("");
  const [busqueda, setBusqueda] = useState("");
  const [empresa, setEmpresa] = useState<EmpresaRow | "manual" | null>(null);
  const lista = useEmpresasList({
    search: busqueda,
    page: 0,
    sort: "contratos",
    order: "desc",
    enabled: !!busqueda && !empresa,
  });
  return (
    // Una línea (`basis-240`, la que deja escribir un nombre entero); lo que sale al buscar baja a la suya.
    <div className="text-tf-meta flex min-w-0 grow basis-240 flex-wrap items-center gap-2 [&>:nth-child(n+3)]:basis-full">
      <h3 className="font-semibold">Encuentra licitaciones para tu empresa</h3>
      {empresa ? (
        <>
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            {empresa === "manual" ? "Elige al menos un criterio" : empresa.nombre_canonico}
            <Button type="button" size="sm" variant="ghost" onClick={() => setEmpresa(null)}>
              Volver a buscar
            </Button>
          </div>
          {empresa === "manual" ? <CriteriosBusqueda /> : <DesdeEmpresa empresa={empresa} />}
        </>
      ) : (
        <>
          <form
            className="flex min-w-0 flex-1 basis-2xl flex-wrap items-center gap-2"
            action={() => setBusqueda(texto.trim())}
          >
            <label htmlFor="buscar-empresa-inicial" className={cn(ROTULO_DATO, "max-lg:basis-full")}>
              Nombre o NIF de tu empresa
            </label>
            <Input
              id="buscar-empresa-inicial"
              className="h-8 w-auto min-w-0 flex-1 basis-32 sm:max-w-sm md:h-7"
              value={texto}
              maxLength={200}
              onChange={(evento) => {
                setTexto(evento.target.value);
                setBusqueda("");
              }}
            />
            <Button type="submit" size="sm" disabled={!texto.trim()}>
              Buscar empresa
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={() => setEmpresa("manual")}>
              Elegir criterios a mano
            </Button>
          </form>
          {busqueda &&
            (lista.isPending || lista.isPlaceholderData ? (
              <p role="status">Buscando empresas…</p>
            ) : lista.error ? (
              <PanelError
                variant="inline"
                title="No se pudieron buscar empresas"
                error={lista.error}
                onRetry={() => void lista.refetch()}
              />
            ) : lista.data.items.length === 0 ? (
              <p role="status">No hay coincidencias. Prueba otro nombre o elige los criterios a mano.</p>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {lista.data.items.map((fila) => (
                  <Button
                    key={fila.empresa_id}
                    type="button"
                    variant="outline"
                    size="sm"
                    className="max-w-full"
                    onClick={() => setEmpresa(fila)}
                  >
                    <span className="truncate">{fila.nombre_canonico}</span>
                    {fila.nif_canonico}
                  </Button>
                ))}
              </div>
            ))}
        </>
      )}
    </div>
  );
}
