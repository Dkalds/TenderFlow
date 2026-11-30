"use client"

import * as React from "react"
import { Slot } from "@radix-ui/react-slot"

import { colocar, conCapaSuperior, GRACIA_MS, Grupo, haciaElContenido, type Lado, useDescartar } from "@/components/ui/tooltip-mecanica"
import { cn } from "@/lib/utils"

/**
 * Tooltip propio, sin `@radix-ui/react-tooltip` ni floating-ui (~49 KB del
 * First Load de cada pantalla del dashboard). Misma API y semántica que la
 * parte de Radix que se usaba: retardo compartido por grupo, apertura con el
 * foco, Escape, contenido recorrible con el ratón (WCAG 1.4.13) y
 * `aria-describedby` hacia un `role="tooltip"`. Por qué no se difirió Radix,
 * qué garantiza y cómo se verificó: `docs/frontend-motion.md`, «Tooltip».
 */

const GrupoContexto = React.createContext(new Grupo(300, 300))

/**
 * Se monta una vez, en el layout del dashboard. `skipDelayDuration` es la
 * regla de emil-design-eng: el primero espera, los vecinos abren al instante.
 */
function TooltipProvider({
  delayDuration = 300,
  skipDelayDuration = 300,
  children,
}: {
  delayDuration?: number
  skipDelayDuration?: number
  children?: React.ReactNode
}) {
  const [grupo] = React.useState(() => new Grupo(delayDuration, skipDelayDuration))
  React.useLayoutEffect(() => grupo.configura(delayDuration, skipDelayDuration), [grupo, delayDuration, skipDelayDuration])
  React.useEffect(() => () => grupo.desmonta(), [grupo])
  return <GrupoContexto.Provider value={grupo}>{children}</GrupoContexto.Provider>
}

interface Estado {
  abierto: boolean
  /** `delayed-open` anima la entrada; `instant-open` (foco, vecino) entra sin ella. */
  estado: "closed" | "delayed-open" | "instant-open"
  id: string
  registrarDisparador: (nodo: HTMLElement | null) => void
  registrarContenido: (nodo: HTMLElement | null) => void
  nodos: () => { disparador: HTMLElement | null; contenido: HTMLElement | null }
  cambiar: (abierto: boolean) => void
  cerrar: () => void
  alEntrar: () => void
  alSalir: (x: number, y: number) => void
  cancelarCierre: () => void
  cerrarConGracia: () => void
}

const TooltipContexto = React.createContext<Estado | null>(null)

function useTooltip(): Estado {
  const estado = React.useContext(TooltipContexto)
  if (!estado) throw new Error("TooltipTrigger y TooltipContent van dentro de <Tooltip>")
  return estado
}

function Tooltip({
  open,
  defaultOpen = false,
  onOpenChange,
  children,
}: {
  open?: boolean
  defaultOpen?: boolean
  onOpenChange?: (abierto: boolean) => void
  children?: React.ReactNode
}) {
  const grupo = React.useContext(GrupoContexto)
  const [interno, setInterno] = React.useState(defaultOpen)
  const abierto = open ?? interno
  const [conAnimacion, setConAnimacion] = React.useState(false)
  const id = React.useId()
  const disparador = React.useRef<HTMLElement | null>(null)
  const contenido = React.useRef<HTMLElement | null>(null)
  const apertura = React.useRef(0)
  const cierre = React.useRef(0)
  // Los temporizadores y el grupo llaman a la versión del último render.
  const ultimo = React.useRef<(abierto: boolean) => void>(() => {})
  const [cerrar] = React.useState(() => () => ultimo.current(false))
  // Los nodos van detrás de funciones: en el contexto, un ref se leería en el render.
  const registrarDisparador = React.useCallback((n: HTMLElement | null) => void (disparador.current = n), [])
  const registrarContenido = React.useCallback((n: HTMLElement | null) => void (contenido.current = n), [])
  const nodos = React.useCallback(() => ({ disparador: disparador.current, contenido: contenido.current }), [])

  // Compara con el valor de este render, como `useControllableState` de Radix:
  // el «?» del glosario alterna en su `onClick` y el cierre por clic que va
  // detrás no lo deshace.
  const cambiar = (siguiente: boolean) => {
    window.clearTimeout(apertura.current)
    window.clearTimeout(cierre.current)
    if (siguiente === abierto) return
    if (siguiente) {
      setConAnimacion(false)
      grupo.abre(cerrar)
    } else {
      grupo.cierra(cerrar)
    }
    if (open === undefined) setInterno(siguiente)
    onOpenChange?.(siguiente)
  }
  React.useLayoutEffect(() => {
    ultimo.current = cambiar
  })

  React.useEffect(() => {
    const temporizadores = [apertura, cierre]
    return () => {
      for (const t of temporizadores) window.clearTimeout(t.current)
      grupo.olvida(cerrar)
    }
  }, [grupo, cerrar])

  const cerrarConGracia = () => {
    window.clearTimeout(cierre.current)
    cierre.current = window.setTimeout(() => ultimo.current(false), GRACIA_MS)
  }

  const estado: Estado = {
    abierto,
    estado: !abierto ? "closed" : conAnimacion ? "delayed-open" : "instant-open",
    id,
    registrarDisparador,
    registrarContenido,
    nodos,
    cambiar,
    cerrar,
    alEntrar: () => {
      window.clearTimeout(cierre.current)
      if (!grupo.conRetardo) return cambiar(true)
      window.clearTimeout(apertura.current)
      apertura.current = window.setTimeout(() => {
        ultimo.current(true)
        setConAnimacion(true)
      }, grupo.delayDuration)
    },
    alSalir: (x, y) => {
      window.clearTimeout(apertura.current)
      if (!abierto) return
      if (haciaElContenido(x, y, contenido.current)) cerrarConGracia()
      else cambiar(false)
    },
    cancelarCierre: () => window.clearTimeout(cierre.current),
    cerrarConGracia,
  }

  return <TooltipContexto.Provider value={estado}>{children}</TooltipContexto.Provider>
}

/** Cada manejador corre después del del usuario, salvo que este haga `preventDefault()`. */
function TooltipTrigger({
  asChild,
  "aria-describedby": describedBy,
  onPointerMove,
  onPointerLeave,
  onPointerDown,
  onPointerUp,
  onFocus,
  onBlur,
  onClick,
  ...props
}: Omit<React.ComponentProps<"button">, "ref"> & { asChild?: boolean }) {
  const { abierto, id, estado, registrarDisparador, alEntrar, alSalir, cambiar } = useTooltip()
  const pulsado = React.useRef(false)
  const movido = React.useRef(false)
  const Comp = asChild ? Slot : "button"

  return (
    <Comp
      aria-describedby={abierto ? [describedBy, id].filter(Boolean).join(" ") : describedBy}
      data-state={estado}
      {...props}
      ref={registrarDisparador}
      onPointerMove={(evento) => {
        onPointerMove?.(evento)
        // El toque no abre por hover.
        if (evento.defaultPrevented || evento.pointerType === "touch" || movido.current) return
        movido.current = true
        alEntrar()
      }}
      onPointerLeave={(evento) => {
        onPointerLeave?.(evento)
        if (evento.defaultPrevented) return
        movido.current = false
        pulsado.current = false
        alSalir(evento.clientX, evento.clientY)
      }}
      onPointerDown={(evento) => {
        onPointerDown?.(evento)
        if (evento.defaultPrevented) return
        pulsado.current = true
        cambiar(false)
      }}
      onPointerUp={(evento) => {
        onPointerUp?.(evento)
        pulsado.current = false
      }}
      onFocus={(evento) => {
        onFocus?.(evento)
        // El foco que trae un clic no abre: el clic ya es la acción.
        if (!evento.defaultPrevented && !pulsado.current) cambiar(true)
      }}
      onBlur={(evento) => {
        onBlur?.(evento)
        pulsado.current = false
        if (!evento.defaultPrevented) cambiar(false)
      }}
      onClick={(evento) => {
        onClick?.(evento)
        if (!evento.defaultPrevented) cambiar(false)
      }}
    />
  )
}

function TooltipContent({
  className,
  side = "top",
  sideOffset = 4,
  children,
}: {
  className?: string
  side?: Lado
  sideOffset?: number
  children?: React.ReactNode
}) {
  const t = useTooltip()
  const { abierto, cerrar, nodos, registrarContenido } = t
  const nodo = React.useRef<HTMLDivElement | null>(null)
  const ref = React.useCallback(
    (elemento: HTMLDivElement | null) => {
      nodo.current = elemento
      registrarContenido(elemento)
    },
    [registrarContenido],
  )
  // Sigue montado mientras dura la animación de salida.
  const [montado, setMontado] = React.useState(abierto)
  if (abierto && !montado) setMontado(true)

  React.useLayoutEffect(() => {
    const elemento = nodo.current
    const ancla = nodos().disparador
    if (!montado || !elemento) return
    if (!abierto) {
      const animacion = getComputedStyle(elemento).animationName
      if (!animacion || animacion === "none") setMontado(false)
      return
    }
    if (conCapaSuperior() && !elemento.matches(":popover-open")) elemento.showPopover()
    if (!ancla) return
    const { lado, x, y, origen } = colocar(
      ancla.getBoundingClientRect(),
      { ancho: elemento.offsetWidth, alto: elemento.offsetHeight },
      { ancho: document.documentElement.clientWidth, alto: document.documentElement.clientHeight },
      side,
      sideOffset,
    )
    elemento.style.left = `${x}px`
    elemento.style.top = `${y}px`
    elemento.style.setProperty("--tooltip-origen", origen)
    elemento.dataset.side = lado
  }, [montado, abierto, side, sideOffset, nodos])

  useDescartar(abierto, cerrar, nodos)
  if (!montado) return null
  return (
    <div
      ref={ref}
      // Capa superior: escapa del `overflow` y de los `transform` de sus
      // ancestros sin portal. Sin la API (jsdom) el atributo solo lo ocultaría.
      popover={conCapaSuperior() ? "manual" : undefined}
      role="tooltip"
      id={t.id}
      data-state={t.estado}
      onPointerEnter={t.cancelarCierre}
      onPointerLeave={t.cerrarConGracia}
      onAnimationEnd={() => {
        if (!abierto) setMontado(false)
      }}
      className={cn(
        // `popover` trae de serie `inset: 0` y `margin: auto`; la posición la pone `colocar`.
        "fixed inset-auto m-0 z-50 overflow-hidden rounded-md border border-border bg-popover px-2.5 py-1.5 text-tf-meta text-popover-foreground shadow-md",
        // Scale from the trigger, not center (apple-design §7 / emil-design-eng).
        "origin-[var(--tooltip-origen)]",
        "data-[state=delayed-open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=delayed-open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=delayed-open]:zoom-in-95",
        className
      )}
    >
      {children}
    </div>
  )
}

export { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider }
