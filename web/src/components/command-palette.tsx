/**
 * Command palette (⌘K) — power-user launcher.
 *
 * Built on the cmdk primitive inside a self-managed overlay. Provides:
 *  - navigation to every dashboard route (admin routes gated by role),
 *  - "jump to licitación by id" when the query looks like an id,
 *  - free-text search handoff to /detalle when it doesn't look like an id,
 *  - búsqueda global (F1.2, `GET /search/global`): expedientes, empresas,
 *    órganos y oportunidades de la organización activa, agrupados por tipo. Un
 *    NIF exacto abre el perfil de la empresa sin pasar por la lista,
 *  - quick actions: open copilot, toggle theme, toggle density.
 *
 * Visibility is driven by the shared UI store so keyboard shortcuts, the hero
 * ask-bar and the top-nav can all open it.
 */
"use client";

import * as React from "react";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { Command } from "cmdk";
import { toast } from "@/lib/toast";
import { AlignJustify, Bookmark, LayoutGrid, Link2, Moon, Sun, type LucideIcon } from "lucide-react";
import { isSpaceVisible, CONSOLE_GROUP_ORDER, CONSOLE_SPACES, type ConsoleGroup } from "@/lib/console-spaces";
import { ICONO_CONCEPTO, ICONO_ENTIDAD } from "@/lib/iconos";

/** Encabezados de los grupos del rail, en la paleta. */
const GROUP_LABELS: Record<ConsoleGroup, string> = {
  trabajo: "Trabajo diario",
  analisis: "Análisis",
  personal: "Tu cuenta",
  organizacion: "Organización",
};
import { useAsistente } from "@/lib/asistente-store";
import { useUiStore } from "@/lib/ui-store";
import { useAccesoEspacios } from "@/hooks/use-acceso-espacios";
import { useDensity } from "@/lib/density";
import { useFilterParams, useWithFilters } from "@/lib/filters";
import { hrefTodas } from "@/lib/plazo-licitaciones";
import { buildExportUrl, triggerDownload } from "@/lib/export";
import { registrarEvento } from "@/lib/analytics";
import {
  destinoResultado,
  ETIQUETA_TIPO,
  PLURAL_TIPO,
  useBusquedaGlobal,
  type ResultadoBusqueda,
  type TipoResultado,
} from "@/hooks/use-busqueda-global";
import { PURSUIT_STATUSES } from "@/hooks/use-pursuits";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { cuandoToca, plazoVisual, statusLabel, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Kbd } from "@/components/ui/kbd";
import { estaCerrada, estadoLabel } from "@/lib/estados";
import { formatCompactCurrency } from "@/lib/utils";

/** Orden de los grupos de resultados: el de `TipoResultado` del backend. */
const TIPOS_ORDEN: TipoResultado[] = ["expediente", "empresa", "organo", "oportunidad"];

/** El icono de cada entidad es el de `lib/iconos.ts`: el mismo que en el rail y las fichas. */
const ICONO_TIPO: Record<TipoResultado, LucideIcon> = {
  expediente: ICONO_ENTIDAD.expediente,
  empresa: ICONO_ENTIDAD.empresa,
  organo: ICONO_ENTIDAD.organo,
  oportunidad: ICONO_ENTIDAD.oportunidad,
};

/**
 * Piel de los grupos y de las filas de la paleta, una vez: el encabezado de
 * grupo es un rótulo de dato (sans a 12 px, en frase) y cada fila un destino.
 */
const GRUPO =
  "px-1 text-muted-foreground [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pt-3 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-tf-micro [&_[cmdk-group-heading]]:font-medium";
const FILA =
  "flex cursor-pointer items-center gap-2 rounded-md px-2 py-2 text-tf-body text-foreground aria-selected:bg-accent aria-selected:text-accent-foreground";
/** Icono de fila: gris. El color es de la acción y la selección, no de la decoración. */
const ICONO_FILA = "h-4 w-4 flex-none text-muted-foreground";

const IconoBuscar = ICONO_CONCEPTO.buscar;
const IconoIr = ICONO_CONCEPTO.ir;
const IconoIa = ICONO_CONCEPTO.ia;
const IconoExportar = ICONO_CONCEPTO.exportar;
const IconoSeguir = ICONO_CONCEPTO.seguir;

/** Encabezado de cada grupo de resultados. */
const GRUPO_TIPO: Record<TipoResultado, string> = {
  expediente: "Expedientes",
  empresa: "Empresas",
  organo: "Órganos",
  oportunidad: "Oportunidades de tu equipo",
};

/**
 * Segunda línea de un resultado. El backend manda el conteo del órgano como
 * número a secas y el estado de la oportunidad como código del workflow; aquí
 * se les pone nombre.
 */
function subtituloResultado(resultado: ResultadoBusqueda): string | null | undefined {
  if (resultado.tipo === "organo" && resultado.subtitulo) return `${resultado.subtitulo} expedientes`;
  if (resultado.tipo === "oportunidad" && resultado.subtitulo) {
    const estado = PURSUIT_STATUSES.find((valor) => valor === resultado.subtitulo);
    return estado ? statusLabel(estado) : resultado.subtitulo;
  }
  return resultado.subtitulo;
}

/** Hasta cuándo se puede ofertar, o en qué quedó. Nada si la API no lo da. */
function SituacionExpediente({ estado, fecha_limite }: ResultadoBusqueda) {
  if (estaCerrada(estado)) return <span>{estadoLabel(estado)}</span>;
  const plazo = plazoVisual(fecha_limite);
  if (!plazo) return null;
  return (
    <span className={tonoPlazo(plazo)}>
      {plazo.banda === "pasado" ? "venció" : "cierra"} {cuandoToca(plazo.dias)}
    </span>
  );
}

/** La segunda línea de un resultado: con qué se distingue de otro de título parecido. */
function DatosResultado({ resultado }: { resultado: ResultadoBusqueda }) {
  const subtitulo = subtituloResultado(resultado);
  const esExpediente = resultado.tipo === "expediente";
  if (!subtitulo && !esExpediente) return null;
  return (
    // Cede el órgano, que se recorta: el importe y el plazo van siempre enteros.
    <span className="text-tf-meta text-muted-foreground [&>*+*]:before:text-muted-foreground flex min-w-0 gap-1 [&>*+*]:flex-none [&>*+*]:before:mr-1 [&>*+*]:before:content-['·']">
      {subtitulo && <span className="truncate">{subtitulo}</span>}
      {esExpediente && resultado.importe != null && <span>{formatCompactCurrency(resultado.importe)}</span>}
      {esExpediente && <SituacionExpediente {...resultado} />}
    </span>
  );
}

/** «expedientes, empresas y órganos»: qué se buscó, en castellano. */
function listaTipos(tipos: readonly string[]): string {
  const nombres = tipos.map((tipo) => PLURAL_TIPO[tipo] ?? tipo);
  if (nombres.length <= 1) return nombres.join("");
  return `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}`;
}

/** Heuristic: a token with a digit and id-like separators is probably a tender id. */
function looksLikeLicitacionId(value: string): boolean {
  const v = value.trim();
  return v.length >= 4 && /\d/.test(v) && /^[A-Za-z0-9][A-Za-z0-9\-_/.]+$/.test(v);
}

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function CommandPalette() {
  const open = useUiStore((s) => s.commandOpen);
  // Mount the palette only while open so each launch starts with a clean query
  // (no reset effect needed) and focus management runs on a fresh mount.
  if (!open) return null;
  return <CommandPaletteInner />;
}

function CommandPaletteInner() {
  const setOpen = useUiStore((s) => s.setCommandOpen);
  const abrirAsistente = useAsistente((s) => s.abrir);
  const openSavedViews = useUiStore((s) => s.openSavedViews);
  const router = useRouter();
  // `resolvedTheme`, no `theme`: con `defaultTheme="system"` el toggle debe
  // partir del tema que se está viendo, no del literal "system".
  const { resolvedTheme, setTheme } = useTheme();
  const { compact, toggleCompact } = useDensity();
  const acceso = useAccesoEspacios();
  const withFilters = useWithFilters();
  const filterParams = useFilterParams();
  // Licitaciones filtra por más cosas de las que sabe exportar la API: su CSV se baja desde la propia pantalla.
  const conExportar = usePathname() !== "/detalle";
  const [search, setSearch] = React.useState("");
  const dialogRef = React.useRef<HTMLDivElement>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const busqueda = useBusquedaGlobal(search);
  const resultados = React.useMemo(() => busqueda.data?.resultados ?? [], [busqueda.data]);

  // Guarda el foco previo, enfoca el buscador al abrir y restaura el foco al cerrar.
  React.useEffect(() => {
    const active = document.activeElement;
    const previousFocus = active instanceof HTMLElement || active instanceof SVGElement ? active : null;
    inputRef.current?.focus();
    return () => {
      if (previousFocus && previousFocus.isConnected) {
        previousFocus.focus();
      }
    };
  }, []);

  // Cierre global con Escape y trampa de foco (Tab / Shift+Tab) dentro del diálogo.
  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        return;
      }
      if (event.key !== "Tab") return;
      const dialog = dialogRef.current;
      if (!dialog) return;
      const focusables = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (el) => !el.hidden && el.tabIndex >= 0,
      );
      if (focusables.length === 0) {
        event.preventDefault();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      if (event.shiftKey) {
        if (active === first || !dialog.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (active === last || !dialog.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [setOpen]);

  const run = React.useCallback(
    (action: () => void) => {
      setOpen(false);
      action();
    },
    [setOpen],
  );

  // Un grupo por familia de espacios; cada espacio multivista despliega sus
  // vistas como destinos propios.
  const spaceGroups = React.useMemo(() => {
    const spaces = CONSOLE_SPACES.filter((space) => isSpaceVisible(space, acceso));
    return CONSOLE_GROUP_ORDER.map((group) => ({
      label: GROUP_LABELS[group],
      items: spaces
        .filter((space) => space.group === group)
        .flatMap((space) => {
          const base = {
            icon: space.icon,
            href: `/${space.slug}`,
            label: space.label,
            // La descripción dice el trabajo que resuelve el espacio; los
            // términos de oficio («CPV», «scoring») van aparte y no se pintan.
            value: `${space.label} ${space.description} ${space.terminos ?? ""}`.trim(),
            hint: undefined as string | undefined,
          };
          if (!space.views || space.views.length < 2) return [base];
          return [
            base,
            ...space.views.map((view) => ({
              icon: space.icon,
              href: `/${space.slug}?vista=${view.key}`,
              label: view.label,
              value: `${space.label} ${view.label}${view.from ? ` /${view.from}` : ""}`,
              hint: space.label as string | undefined,
            })),
          ];
        }),
    })).filter((group) => group.items.length > 0);
  }, [acceso]);
  const idQuery = search.trim();
  const showJump = looksLikeLicitacionId(idQuery);
  const showSearch = idQuery.length >= 2 && !showJump;
  const hasActiveFilters = Object.keys(filterParams).length > 0;

  // Resultados de la búsqueda global, agrupados por tipo en el orden del
  // backend. Sólo se pintan los de la búsqueda vigente: mientras el debounce no
  // alcanza lo tecleado, la respuesta anterior hablaría de otro término.
  const gruposResultados = React.useMemo(
    () =>
      busqueda.pendiente
        ? []
        : TIPOS_ORDEN.map((tipo) => ({
            tipo,
            items: resultados.filter((resultado) => resultado.tipo === tipo),
          })).filter((grupo) => grupo.items.length > 0),
    [busqueda.pendiente, resultados],
  );
  const sinCoincidencias =
    !busqueda.pendiente && busqueda.data != null && busqueda.data.sin_busqueda == null && resultados.length === 0;

  const abrirResultado = React.useCallback(
    (resultado: ResultadoBusqueda) => {
      registrarEvento("busqueda_realizada", {
        superficie: "paleta",
        con_resultados: "si",
        tipo_resultado: resultado.tipo,
      });
      // Un expediente abre su ficha junto a la pantalla en la que estabas, como en las listas.
      run(() =>
        resultado.tipo === "expediente" ? abrirFicha(resultado.id) : router.push(destinoResultado(resultado)),
      );
    },
    [router, run],
  );

  // Un NIF exacto es una identificación, no una búsqueda: quien lo teclea sabe
  // a quién busca, y enseñarle una lista de un elemento que hay que pulsar es
  // un paso de más (criterio de F1.2). Se abre en cuanto llega la respuesta.
  const exacto = busqueda.pendiente ? undefined : resultados.find((resultado) => resultado.exacto);
  const destinoExacto = exacto ? destinoResultado(exacto) : null;
  const exactoRef = React.useRef<ResultadoBusqueda | undefined>(undefined);
  React.useEffect(() => {
    exactoRef.current = exacto;
  });
  React.useEffect(() => {
    if (destinoExacto == null || exactoRef.current == null) return;
    abrirResultado(exactoRef.current);
  }, [destinoExacto, abrirResultado]);

  return (
    <div
      ref={dialogRef}
      className="fixed inset-0 z-[60] flex items-start justify-center p-4 pt-[12vh] sm:pt-[18vh]"
      role="dialog"
      aria-modal="true"
      aria-label="Paleta de comandos"
    >
      <button
        type="button"
        aria-label="Cerrar paleta de comandos"
        // Sin animación a propósito: toggle vía atajo de teclado (⌘K), acción
        // de alta frecuencia para power users. Raycast/Spotlight no animan su
        // apertura y esa es la referencia (improve-animations).
        // El mismo velo que el diálogo y el panel lateral, sin desenfoque.
        className="bg-scrim absolute inset-0"
        onClick={() => setOpen(false)}
      />
      <Command
        label="Paleta de comandos"
        // Capa modal: superficie opaca (el velo ya la aísla) y la sombra de lo
        // modal, `shadow-lg`, igual que el diálogo.
        className="border-border bg-popover text-popover-foreground relative z-10 w-full max-w-xl overflow-hidden rounded-xl border shadow-lg"
        loop
      >
        {/* El foco se dice en la fila entera: el recuadro del campo quedaba suelto dentro de ella. */}
        <div className="border-divider focus-within:border-ring flex items-center gap-3 border-b-2 px-4">
          {/* Es un buscador: lupa, no destello. */}
          <IconoBuscar className={ICONO_FILA} aria-hidden="true" />
          <Command.Input
            ref={inputRef}
            value={search}
            onValueChange={setSearch}
            placeholder="Licitación, órgano, empresa, NIF o página…"
            className="text-campo placeholder:text-muted-foreground h-13 w-full bg-transparent focus-visible:outline-none!"
          />
          <Kbd className="text-muted-foreground hidden px-1.5 sm:inline-flex">Esc</Kbd>
        </div>

        <Command.List className="max-h-[min(60vh,420px)] overflow-y-auto p-2">
          <Command.Empty className="text-tf-body text-muted-foreground py-6 text-center">Sin resultados.</Command.Empty>

          {(showJump || showSearch) && (
            <Command.Group heading="Saltar a" className={GRUPO}>
              {showJump && (
                <Command.Item
                  value={`licitacion ${idQuery}`}
                  onSelect={() => run(() => router.push(`/detalle?lic=${encodeURIComponent(idQuery)}`))}
                  className={FILA}
                >
                  <IconoIr className={ICONO_FILA} aria-hidden="true" />
                  Ir a licitación <span className="text-tf-meta font-mono">{idQuery}</span>
                </Command.Item>
              )}
              {showSearch && (
                <Command.Item
                  value={`buscar ${idQuery}`}
                  onSelect={() => {
                    if (sinCoincidencias) {
                      registrarEvento("busqueda_realizada", { superficie: "paleta", con_resultados: "no" });
                    }
                    run(() => router.push(hrefTodas({ q: idQuery })));
                  }}
                  className={FILA}
                >
                  <IconoBuscar className={ICONO_FILA} aria-hidden="true" />
                  {/* Texto libre, no un código: en sans y entre comillas latinas. */}
                  <span className="min-w-0 truncate">
                    Buscar <span className="font-medium">«{idQuery}»</span> en licitaciones
                  </span>
                </Command.Item>
              )}
            </Command.Group>
          )}

          {/* Búsqueda global (F1.2). Sin coincidencias se dice qué se buscó —y
              que sin organización no se buscan oportunidades—, y la salida es
              el «Buscar en licitaciones» de arriba, que manda el texto a
              Detalle. */}
          {sinCoincidencias && busqueda.data && (
            <p role="status" className="text-tf-meta text-muted-foreground px-3 py-2">
              Sin coincidencias para «{busqueda.q}» en {listaTipos(busqueda.data.tipos_buscados ?? [])}.
              {!(busqueda.data.tipos_buscados ?? []).includes("oportunidad") &&
                " Sin organización activa no se buscan oportunidades."}
            </p>
          )}
          {busqueda.isError && (
            <p role="status" className="text-tf-meta text-muted-foreground px-3 py-2">
              La búsqueda de expedientes, empresas y órganos no respondió. Puedes buscar el texto en licitaciones.
            </p>
          )}
          {gruposResultados.map((grupo) => {
            const Icon = ICONO_TIPO[grupo.tipo];
            return (
              <Command.Group key={grupo.tipo} heading={GRUPO_TIPO[grupo.tipo]} className={GRUPO}>
                {grupo.items.map((resultado) => (
                  <Command.Item
                    key={`${resultado.tipo}:${resultado.id}`}
                    // El término va en `keywords`: el filtro de cmdk compara lo
                    // tecleado con el valor, y un resultado encontrado por NIF o
                    // por nombre normalizado no tiene por qué contenerlo.
                    value={`${resultado.tipo}:${resultado.id}`}
                    keywords={[idQuery, resultado.titulo]}
                    onSelect={() => abrirResultado(resultado)}
                    className={FILA}
                  >
                    <Icon className={ICONO_FILA} aria-hidden="true" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate">
                        <TituloLicitacion titulo={resultado.titulo} unaLinea="siempre" />
                      </span>
                      <DatosResultado resultado={resultado} />
                    </span>
                    <span className="sr-only">, {ETIQUETA_TIPO[resultado.tipo]}</span>
                  </Command.Item>
                ))}
              </Command.Group>
            );
          })}

          <Command.Group heading="Acciones" className={GRUPO}>
            <Command.Item
              value="asistente copiloto preguntar ask ia"
              onSelect={() => run(() => abrirAsistente())}
              className={FILA}
            >
              <IconoIa className={ICONO_FILA} aria-hidden="true" />
              Abrir asistente
            </Command.Item>
            <Command.Item
              value="tema theme oscuro claro dark light"
              onSelect={() => run(() => setTheme(resolvedTheme === "dark" ? "light" : "dark"))}
              className={FILA}
            >
              {resolvedTheme === "dark" ? (
                <Sun className={ICONO_FILA} aria-hidden="true" />
              ) : (
                <Moon className={ICONO_FILA} aria-hidden="true" />
              )}
              Cambiar tema ({resolvedTheme === "dark" ? "claro" : "oscuro"})
            </Command.Item>
            <Command.Item
              value="densidad compacta normal density"
              onSelect={() => run(() => toggleCompact())}
              className={FILA}
            >
              {compact ? (
                <LayoutGrid className={ICONO_FILA} aria-hidden="true" />
              ) : (
                <AlignJustify className={ICONO_FILA} aria-hidden="true" />
              )}
              Densidad {compact ? "normal" : "compacta"}
            </Command.Item>
          </Command.Group>

          {hasActiveFilters && (
            <Command.Group heading="Acciones con filtros" className={GRUPO}>
              <Command.Item
                value="guardar vista actual saved view"
                onSelect={() => run(() => openSavedViews())}
                className={FILA}
              >
                <Bookmark className={ICONO_FILA} aria-hidden="true" />
                Guardar vista actual
              </Command.Item>
              <Command.Item
                value="crear regla watchlist alerta filtros"
                onSelect={() =>
                  run(() => router.push(`/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(filterParams))}`))
                }
                className={FILA}
              >
                <IconoSeguir className={ICONO_FILA} aria-hidden="true" />
                Crear regla de watchlist con estos filtros
              </Command.Item>
              {/* `excel` es el valor que declara la API; `xlsx` es sólo la extensión del fichero y devolvía un 422. */}
              {conExportar &&
                (
                  [
                    { formato: "csv", nombre: "CSV", value: "exportar csv vista actual" },
                    { formato: "excel", nombre: "Excel", value: "exportar excel xlsx vista actual" },
                  ] as const
                ).map(({ formato, nombre, value }) => (
                  <Command.Item
                    key={formato}
                    value={value}
                    onSelect={() =>
                      run(() => void triggerDownload(buildExportUrl("/api/v1/exports/download", formato, filterParams)))
                    }
                    className={FILA}
                  >
                    <IconoExportar className={ICONO_FILA} aria-hidden="true" />
                    Exportar {nombre} (vista actual)
                  </Command.Item>
                ))}
              <Command.Item
                value="copiar enlace con filtros link"
                onSelect={() =>
                  run(() => {
                    // Se avisa cuando el portapapeles responde: el navegador puede rechazarlo.
                    navigator.clipboard.writeText(window.location.href).then(
                      () => toast.success("Enlace copiado"),
                      () => toast.error("No se pudo copiar el enlace"),
                    );
                  })
                }
                className={FILA}
              >
                <Link2 className={ICONO_FILA} aria-hidden="true" />
                Copiar enlace con filtros
              </Command.Item>
            </Command.Group>
          )}

          {/* Destinos: los espacios de la consola, no las rutas heredadas. Cada
              vista es su propia entrada, así que ⌘K salta directo al corte
              (`/mercado?vista=territorio`) en vez de pasar por un redirect. */}
          {spaceGroups.map((group) => (
            <Command.Group key={group.label} heading={group.label} className={GRUPO}>
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <Command.Item
                    key={item.href}
                    value={item.value}
                    onSelect={() => run(() => router.push(withFilters(item.href)))}
                    className={FILA}
                  >
                    <Icon className={ICONO_FILA} aria-hidden="true" />
                    {item.label}
                    {item.hint && <span className="text-tf-micro text-muted-foreground ml-auto">{item.hint}</span>}
                  </Command.Item>
                );
              })}
            </Command.Group>
          ))}
        </Command.List>
      </Command>
    </div>
  );
}
