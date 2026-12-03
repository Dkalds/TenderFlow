"use client";

import * as React from "react";
import type { FeatureCollection, Feature, Geometry } from "geojson";
import type { Layer, LeafletMouseEvent } from "leaflet";
import { GeoJSON, MapContainer, ZoomControl } from "react-leaflet";
// El CSS de Leaflet se importaba en el layout raíz, así que la landing pública
// —donde no hay mapa— se llevaba 16 KB de estilos y los PNG de los marcadores.
// Va con el único componente que lo usa.
import "leaflet/dist/leaflet.css";
import { useTheme } from "next-themes";
import { useQuery } from "@tanstack/react-query";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { estaticosKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { formatNumber } from "@/lib/utils";

interface CcaaData {
  ccaa: string;
  value: number;
}

interface SpainMapProps {
  data: CcaaData[];
  metric?: string;
  colorScale?: "blue" | "green" | "orange";
  height?: number;
  className?: string;
  onCcaaClick?: (ccaa: string) => void;
}

// Maps GeoJSON "name" → canonical name used by the app
const GEO_TO_CANONICAL: Record<string, string> = {
  "Castilla-Leon": "Castilla y León",
  Cataluña: "Cataluña",
  Ceuta: "Ceuta",
  Murcia: "Murcia",
  "La Rioja": "La Rioja",
  Baleares: "Islas Baleares",
  Canarias: "Canarias",
  Cantabria: "Cantabria",
  Andalucia: "Andalucía",
  Asturias: "Asturias",
  Valencia: "Comunidad Valenciana",
  Melilla: "Melilla",
  Navarra: "Navarra",
  Galicia: "Galicia",
  Aragon: "Aragón",
  Madrid: "Madrid",
  Extremadura: "Extremadura",
  "Castilla-La Mancha": "Castilla-La Mancha",
  "Pais Vasco": "País Vasco",
};

// Name normalization for incoming data
const CCAA_ALIASES: Record<string, string> = {
  "comunidad de madrid": "Madrid",
  madrid: "Madrid",
  cataluña: "Cataluña",
  catalunya: "Cataluña",
  "país vasco": "País Vasco",
  euskadi: "País Vasco",
  "pais vasco": "País Vasco",
  "comunidad valenciana": "Comunidad Valenciana",
  "comunitat valenciana": "Comunidad Valenciana",
  valencia: "Comunidad Valenciana",
  andalucía: "Andalucía",
  andalucia: "Andalucía",
  "castilla y león": "Castilla y León",
  "castilla y leon": "Castilla y León",
  "castilla-la mancha": "Castilla-La Mancha",
  "castilla la mancha": "Castilla-La Mancha",
  galicia: "Galicia",
  asturias: "Asturias",
  "principado de asturias": "Asturias",
  cantabria: "Cantabria",
  navarra: "Navarra",
  "comunidad foral de navarra": "Navarra",
  "la rioja": "La Rioja",
  aragón: "Aragón",
  aragon: "Aragón",
  extremadura: "Extremadura",
  murcia: "Murcia",
  "región de murcia": "Murcia",
  "region de murcia": "Murcia",
  "islas baleares": "Islas Baleares",
  "illes balears": "Islas Baleares",
  baleares: "Islas Baleares",
  canarias: "Canarias",
  "islas canarias": "Canarias",
  ceuta: "Ceuta",
  melilla: "Melilla",
};

function normalizeCcaa(name: string): string {
  const lower = name.toLowerCase().trim();
  return CCAA_ALIASES[lower] ?? name;
}

const COLOR_SCALES = {
  light: {
    blue: { light: "hsl(197 40% 93%)", dark: "hsl(197 70% 30%)" },
    green: { light: "hsl(150 45% 92%)", dark: "hsl(152 70% 26%)" },
    orange: { light: "hsl(26 70% 93%)", dark: "hsl(22 80% 38%)" },
  },
  dark: {
    blue: { light: "hsl(198 30% 12%)", dark: "hsl(194 85% 60%)" },
    green: { light: "hsl(155 30% 12%)", dark: "hsl(150 65% 48%)" },
    orange: { light: "hsl(24 30% 12%)", dark: "hsl(26 90% 60%)" },
  },
} as const;

function interpolateColor(t: number, scale: "blue" | "green" | "orange", mode: "light" | "dark"): string {
  const s = COLOR_SCALES[mode][scale];
  const parse = (c: string) => {
    const m = c.match(/hsl\((\d+)\s+(\d+)%\s+(\d+)%\)/);
    return m ? { h: +m[1], s: +m[2], l: +m[3] } : { h: 0, s: 0, l: 50 };
  };
  const from = parse(s.light);
  const to = parse(s.dark);
  const h = from.h + (to.h - from.h) * t;
  const sat = from.s + (to.s - from.s) * t;
  const l = from.l + (to.l - from.l) * t;
  return `hsl(${h} ${sat}% ${l}%)`;
}

/**
 * Cifra abreviada para la etiqueta de cada comunidad, con las abreviaturas
 * castellanas («1,5 mil M», «2,3 M», «4,5 mil») y la coma de `formatNumber`.
 * La versión anterior ponía «1.5B»: una «B» que en castellano se lee como
 * billón (10¹²) y un punto decimal al lado de los puntos de millar del resto
 * de la pantalla.
 */
function formatCompact(n: number): string {
  const unDecimal = (x: number) => formatNumber(Math.round(x * 10) / 10);
  if (n >= 1_000_000_000) return `${unDecimal(n / 1_000_000_000)} mil M`;
  if (n >= 1_000_000) return `${unDecimal(n / 1_000_000)} M`;
  if (n >= 1_000) return `${unDecimal(n / 1_000)} mil`;
  return formatNumber(n);
}

type LayerConElemento = Layer & {
  getElement?: () => Element | undefined;
};

function tooltipHtml(canonical: string, val: number | undefined): string {
  const label = val != null ? formatCompact(val) : "";
  return `<div style="text-align:center;font-weight:600;font-size:11px;line-height:1.2">
            ${canonical}<br/>
            <span style="font-size:13px">${label}</span>
          </div>`;
}

function regionAriaLabel(canonical: string, metric: string, val: number | undefined): string {
  return `${canonical}: ${metric} ${val != null ? formatNumber(val) : "sin datos"}. Filtrar por esta comunidad`;
}

async function cargarGeoCcaa({ signal }: { signal: AbortSignal }): Promise<FeatureCollection> {
  const respuesta = await fetch("/spain-ccaa.json", { signal });
  if (!respuesta.ok) throw new Error(`HTTP ${respuesta.status}`);
  return (await respuesta.json()) as FeatureCollection;
}

export const SpainMap = React.memo(function SpainMap({
  data,
  metric = "Valor",
  colorScale = "blue",
  height = 500,
  className,
  onCcaaClick,
}: SpainMapProps) {
  const { resolvedTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  const { data: geoData, isError: geoError } = useQuery({
    queryKey: estaticosKeys.geoCcaa,
    queryFn: cargarGeoCcaa,
    // Los contornos no cambian en la sesión: una sola petición, aunque el mapa
    // se monte y desmonte al cambiar de pestaña.
    staleTime: Infinity,
    gcTime: 24 * 60 * 60 * 1000,
    // El fallo ya se pinta en el hueco del mapa; el toast lo repetiría.
    meta: META_ERROR_EN_LINEA,
  });
  const [hoveredCcaa, setHoveredCcaa] = React.useState<string | null>(null);
  const [tooltipPos, setTooltipPos] = React.useState({ x: 0, y: 0 });
  const mapHelpId = React.useId();
  const tooltipFrameRef = React.useRef<number | null>(null);
  const pendingTooltipPosRef = React.useRef<{ x: number; y: number } | null>(null);

  const cancelTooltipFrame = React.useCallback(() => {
    if (tooltipFrameRef.current != null) {
      cancelAnimationFrame(tooltipFrameRef.current);
      tooltipFrameRef.current = null;
    }
    pendingTooltipPosRef.current = null;
  }, []);

  const scheduleTooltipPos = React.useCallback((x: number, y: number) => {
    pendingTooltipPosRef.current = { x, y };
    if (tooltipFrameRef.current != null) return;
    tooltipFrameRef.current = requestAnimationFrame(() => {
      tooltipFrameRef.current = null;
      const next = pendingTooltipPosRef.current;
      pendingTooltipPosRef.current = null;
      if (next) setTooltipPos(next);
    });
  }, []);

  React.useEffect(() => cancelTooltipFrame, [cancelTooltipFrame]);

  const valueMap = React.useMemo(() => {
    const map = new Map<string, number>();
    for (const d of data) {
      map.set(normalizeCcaa(d.ccaa), d.value);
    }
    return map;
  }, [data]);

  const valueMapRef = React.useRef(valueMap);
  const onCcaaClickRef = React.useRef(onCcaaClick);
  const metricRef = React.useRef(metric);
  const layersRef = React.useRef(new Map<string, LayerConElemento>());

  React.useEffect(() => {
    valueMapRef.current = valueMap;
    onCcaaClickRef.current = onCcaaClick;
    metricRef.current = metric;

    for (const [canonical, layer] of layersRef.current) {
      const val = valueMap.get(canonical);
      if (typeof layer.setTooltipContent === "function") {
        layer.setTooltipContent(tooltipHtml(canonical, val));
      }
      const el = layer.getElement?.();
      if (el) {
        if (onCcaaClick) {
          el.setAttribute("tabindex", "0");
          el.setAttribute("role", "button");
          el.setAttribute("aria-label", regionAriaLabel(canonical, metric, val));
        } else {
          el.removeAttribute("tabindex");
          el.removeAttribute("role");
          el.removeAttribute("aria-label");
        }
      }
    }
  }, [valueMap, onCcaaClick, metric]);

  const { minVal, maxVal } = React.useMemo(() => {
    const values = data.map((d) => d.value);
    return { minVal: Math.min(...values, 0), maxVal: Math.max(...values, 1) };
  }, [data]);

  const getColor = React.useCallback(
    (ccaa: string) => {
      const val = valueMap.get(ccaa);
      if (val == null) return dark ? "hsl(30 6% 16%)" : "hsl(36 12% 91%)";
      const t = maxVal === minVal ? 0.5 : (val - minVal) / (maxVal - minVal);
      return interpolateColor(t, colorScale, dark ? "dark" : "light");
    },
    [valueMap, minVal, maxVal, colorScale, dark],
  );

  const hoveredValue = hoveredCcaa ? valueMap.get(hoveredCcaa) : undefined;

  const style = React.useCallback(
    (feature: Feature<Geometry, { name: string }> | undefined) => {
      const geoName = feature?.properties?.name ?? "";
      const canonical = GEO_TO_CANONICAL[geoName] ?? geoName;
      const isHovered = canonical === hoveredCcaa;
      return {
        fillColor: getColor(canonical),
        fillOpacity: 0.85,
        color: dark
          ? isHovered
            ? "hsl(36 12% 90%)"
            : "hsl(34 10% 40%)"
          : isHovered
            ? "hsl(30 14% 15%)"
            : "hsl(34 10% 55%)",
        weight: isHovered ? 2.5 : 1,
      };
    },
    [getColor, hoveredCcaa, dark],
  );

  const onEachFeature = React.useCallback(
    (feature: Feature<Geometry, { name: string }>, layer: Layer) => {
      const geoName = feature.properties?.name ?? "";
      const canonical = GEO_TO_CANONICAL[geoName] ?? geoName;
      const layerConElemento = layer as LayerConElemento;
      layersRef.current.set(canonical, layerConElemento);
      const val = valueMapRef.current.get(canonical);

      // Permanent label in the center of each region
      if ("bindTooltip" in layer && typeof layer.bindTooltip === "function") {
        (layer as Layer & { bindTooltip: (content: string, opts: Record<string, unknown>) => void }).bindTooltip(
          tooltipHtml(canonical, val),
          {
            permanent: true,
            direction: "center",
            className: "ccaa-label",
          },
        );
      }

      if ("on" in layer && typeof layer.on === "function") {
        layer.on({
          mouseover: () => setHoveredCcaa(canonical),
          mouseout: () => {
            cancelTooltipFrame();
            setHoveredCcaa(null);
          },
          mousemove: (e: LeafletMouseEvent) => {
            scheduleTooltipPos(e.containerPoint.x, e.containerPoint.y);
          },
          click: () => onCcaaClickRef.current?.(canonical),
          remove: () => {
            if (layersRef.current.get(canonical) === layerConElemento) {
              layersRef.current.delete(canonical);
            }
          },
          // Teclado y lector: Leaflet pinta cada región como un `<path>` sin
          // foco ni nombre, así que el clic que filtra sólo existía para el
          // ratón. Cuando la región filtra, su trazo pasa a ser un botón con
          // nombre (comunidad y valor), entra en el orden de tabulación y
          // responde a Intro y Espacio; el foco reutiliza el resaltado del
          // hover, que es el indicador visible.
          add: () => {
            const el = layerConElemento.getElement?.();
            if (!el) return;
            if (onCcaaClickRef.current) {
              el.setAttribute("tabindex", "0");
              el.setAttribute("role", "button");
              el.setAttribute(
                "aria-label",
                regionAriaLabel(canonical, metricRef.current, valueMapRef.current.get(canonical)),
              );
            }
            el.addEventListener("keydown", (event) => {
              const handler = onCcaaClickRef.current;
              if (!handler) return;
              const tecla = (event as KeyboardEvent).key;
              if (tecla !== "Enter" && tecla !== " ") return;
              event.preventDefault();
              handler(canonical);
            });
            el.addEventListener("focus", () => setHoveredCcaa(canonical));
            el.addEventListener("blur", () => setHoveredCcaa(null));
          },
        });
      }
    },
    [cancelTooltipFrame, scheduleTooltipPos],
  );

  if (!geoData) {
    return (
      <div
        className={cn("border-border bg-card flex items-center justify-center rounded-md border", className)}
        style={{ height }}
      >
        <span className="text-muted-foreground text-tf-meta">{geoError ? "No se pudo cargar el mapa" : "Cargando mapa…"}</span>
      </div>
    );
  }

  return (
    <div
      role="region"
      aria-label={`Mapa de España por comunidad autónoma: ${metric}`}
      aria-describedby={onCcaaClick ? mapHelpId : undefined}
      className={cn("border-border relative w-full overflow-hidden rounded-md border", className)}
    >
      {onCcaaClick && (
        <p id={mapHelpId} className="sr-only">
          Cada comunidad es un botón: recórrelas con Tabulador y pulsa Intro para filtrar por ella.
          La misma información está en la tabla de comunidades.
        </p>
      )}
      <MapContainer
        center={[40.0, -3.7]}
        zoom={6}
        minZoom={5}
        maxZoom={8}
        zoomControl={false}
        scrollWheelZoom
        style={{ height, width: "100%", background: "hsl(var(--card))" }}
      >
        <ZoomControl position="bottomright" />
        <GeoJSON
          key={`${colorScale}-${data.length}-${maxVal}-${resolvedTheme}`}
          data={geoData}
          style={style}
          onEachFeature={onEachFeature}
        />
      </MapContainer>

      {/* Hover tooltip */}
      {hoveredCcaa && (
        <div
          role="tooltip"
          className="border-border bg-popover text-popover-foreground pointer-events-none absolute z-[1000] -translate-x-1/2 -translate-y-full rounded-md border px-2.5 py-1.5 text-tf-meta shadow-md"
          style={{ left: tooltipPos.x, top: tooltipPos.y - 12 }}
        >
          <p className="font-semibold">{hoveredCcaa}</p>
          <p>
            {metric}: {hoveredValue != null ? formatNumber(hoveredValue) : "Sin datos"}
          </p>
        </div>
      )}
    </div>
  );
});
