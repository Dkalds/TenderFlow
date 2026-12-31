"use client";

import * as React from "react";
import { Flag, Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import type { TareaPlantilla } from "@/hooks/use-plantilla-tareas";
import { medidas } from "@/lib/medidas";
import { cn, formatDia } from "@/lib/utils";
import type { Metodo } from "../../_hooks/use-metodo";
import { caeEn, type Ejemplo } from "../../_lib/metodo";
import { CampoEntero, MasMenos } from "./mas-menos";

const SUGERIDAS = [
  { titulo: "Leer el pliego entero", dias_antes_limite: 25 },
  { titulo: "Visitar las instalaciones", dias_antes_limite: 20 },
  { titulo: "Pedir la garantía provisional", dias_antes_limite: 14 },
  { titulo: "Revisión de otra persona", dias_antes_limite: 3 },
];
/** Con una semana por delante aún se llega a todo: de ahí parte la que se escribe a mano. */
const DIAS_DE_PARTIDA = 7;
const MAX_DIAS = 365;
/** Las marcas de la regla, además de la bandera. */
const MARCAS = 4;

const FILA = "flex flex-wrap items-center gap-x-4 gap-y-2 md:grid md:grid-cols-[15rem_minmax(0,1fr)_8.5rem_11.5rem]";
/** La cuenta atrás de la fila. El margen es media bola: las de los extremos no pisan lo de al lado. */
const REGLA = "relative mx-5 flex-1";

const diasAntes = (dias: number) => (dias === 0 ? "el mismo día" : dias === 1 ? "1 día antes" : `${dias} días antes`);

/** Las tareas con las que nace cada oferta al empezar a prepararla, sobre los días que faltan para entregarla. */
export function Tareas({ metodo }: { metodo: Metodo }) {
  const { tareas, maxTareas, editaTareas, ejemplo } = metodo;
  const [recien, setRecien] = React.useState<number | null>(null);
  const lista = tareas.valor;
  if (!lista) return <Skeleton className="h-96 w-full" />;

  const mayor = Math.max(DIAS_DE_PARTIDA * MARCAS, ...lista.map(({ dias_antes_limite: dias }) => dias ?? 0));
  const tramo = Math.ceil(mayor / MARCAS / 7) * 7;
  const total = tramo * MARCAS;
  const cambiar = (i: number, cambio: Partial<TareaPlantilla>) =>
    tareas.cambiar(lista.map((tarea, j) => (j === i ? { ...tarea, ...cambio } : tarea)));
  const caben = lista.length < maxTareas;
  const sugeridas = SUGERIDAS.filter(({ titulo }) => !lista.some((tarea) => tarea.titulo === titulo));

  /** En su sitio de la cuenta atrás; una sin nombre va al final, donde se está escribiendo. */
  const anadir = (tarea: TareaPlantilla) => {
    const antesDe = tarea.titulo
      ? lista.findIndex(({ dias_antes_limite: dias }) => (dias ?? -1) < (tarea.dias_antes_limite ?? -1))
      : -1;
    const sitio = antesDe === -1 ? lista.length : antesDe;
    tareas.cambiar(lista.toSpliced(sitio, 0, tarea));
    setRecien(tarea.titulo ? null : sitio);
  };

  return (
    <section aria-labelledby="metodo-tareas">
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
        <h3 id="metodo-tareas" className="font-display text-tf-title font-semibold">
          Cuenta atrás hasta entregar
        </h3>
        <p className="text-tf-body text-muted-foreground">
          Se crean solas al empezar a preparar.
          {ejemplo && lista.length
            ? ` De ejemplo, ${ejemplo.nombre}, que cierra el ${formatDia(ejemplo.plazo, { day: "numeric", month: "long" })}.`
            : null}
        </p>
      </div>
      {lista.length ? (
        <>
          <div aria-hidden="true" className={cn(FILA, "text-tf-body text-muted-foreground mt-3 h-8 max-md:hidden")}>
            <span>Días que faltan</span>
            <span className={cn(REGLA, "tf-tnum h-5")}>
              {Array.from({ length: MARCAS }, (_, k) => (
                <span key={k} className="absolute inset-x-0" ref={medidas({ translate: `${(k / MARCAS) * 100}% 0` })}>
                  <span className="absolute left-0 -translate-x-1/2">{total - k * tramo}</span>
                </span>
              ))}
              <Flag className="fill-sol text-sol-foreground dark:text-sol absolute -right-2 size-4.5" />
            </span>
          </div>
          <ol>
            {lista.map((tarea, i) => (
              <Fila
                key={i}
                tarea={tarea}
                total={total}
                ejemplo={ejemplo}
                edita={editaTareas}
                recien={recien === i}
                onCambiar={(cambio) => cambiar(i, cambio)}
                onQuitar={() => {
                  setRecien(null);
                  tareas.cambiar(lista.toSpliced(i, 1));
                }}
              />
            ))}
          </ol>
        </>
      ) : (
        <p className="text-tf-body text-muted-foreground mt-4 max-w-lg text-pretty">
          {editaTareas
            ? "Pon aquí lo que hacéis siempre y cada oferta nueva empezará con su lista y sus fechas."
            : "Quien administra el equipo todavía no ha puesto ninguna."}
        </p>
      )}
      {editaTareas ? (
        <div className={cn("text-tf-body flex flex-wrap items-center gap-2 pt-4", lista.length ? "border-t" : null)}>
          <span className="text-muted-foreground mr-2">Añadir</span>
          {sugeridas.map((tarea) => (
            <Button
              key={tarea.titulo}
              type="button"
              variant="outline"
              className="bg-card max-md:h-11"
              disabled={!caben}
              onClick={() => anadir(tarea)}
            >
              <Plus aria-hidden="true" />
              {tarea.titulo}
            </Button>
          ))}
          <Button
            type="button"
            variant="outline"
            className="bg-card max-md:h-11"
            disabled={!caben}
            onClick={() => anadir({ titulo: "", dias_antes_limite: DIAS_DE_PARTIDA })}
          >
            <Plus aria-hidden="true" />
            Otra
          </Button>
          <span className="text-muted-foreground basis-full">
            {caben ? "Cambiarlas no toca las que ya están creadas." : `Caben ${maxTareas}, y ya están todas.`}
          </span>
        </div>
      ) : null}
    </section>
  );
}

function Fila({
  tarea: { titulo, dias_antes_limite: dias = null },
  total,
  ejemplo,
  edita,
  recien,
  onCambiar,
  onQuitar,
}: {
  tarea: TareaPlantilla;
  total: number;
  ejemplo: Ejemplo | null;
  edita: boolean;
  recien: boolean;
  onCambiar: (cambio: Partial<TareaPlantilla>) => void;
  onQuitar: () => void;
}) {
  const campo = React.useRef<HTMLInputElement>(null);
  // La que se acaba de pedir está vacía: se escribe su nombre sin ir a buscarla.
  React.useEffect(() => {
    if (recien) campo.current?.focus();
  }, [recien]);
  const cae = dias != null && ejemplo ? caeEn(ejemplo.plazo, dias) : null;
  const nombre = titulo || "Tarea sin nombre";
  return (
    <li className={cn(FILA, "text-tf-body border-t py-2.5 md:min-h-14 md:py-1.5")}>
      {edita ? (
        <Input
          ref={campo}
          aria-label="Nombre de la tarea"
          value={titulo}
          maxLength={300}
          placeholder="Qué hay que hacer"
          onChange={({ target }) => onCambiar({ titulo: target.value })}
          className="hover:border-input focus-visible:border-input -ml-2 h-11 border-transparent px-2 font-semibold max-md:w-auto max-md:min-w-0 max-md:flex-1 max-md:basis-1/2 md:h-9"
        />
      ) : (
        <strong className="font-semibold max-md:min-w-0 max-md:flex-1 max-md:basis-1/2">{titulo}</strong>
      )}
      <span className={cn(REGLA, "h-10 max-md:order-1 max-md:basis-20")}>
        {dias == null ? null : (
          <>
            <span
              aria-hidden="true"
              className="bg-primary-ramp-1 absolute inset-x-0 top-1/2 h-1 origin-right -translate-y-1/2 transition-[scale] duration-200 motion-reduce:transition-none"
              ref={medidas({ scale: `${Math.min(1, dias / total)} 1` })}
            />
            <span
              className="absolute inset-0 transition-[translate] duration-200 motion-reduce:transition-none"
              ref={medidas({ translate: `${((total - dias) / total) * 100}% 0` })}
            >
              <span
                className={cn(
                  "tf-tnum absolute top-1/2 left-0 grid h-7 min-w-10 -translate-1/2 place-items-center rounded-full px-2 font-semibold",
                  cae?.festivo ? "bg-sol text-sol-foreground" : "bg-primary text-primary-foreground",
                )}
              >
                <span aria-hidden="true">{dias}</span>
                <span className="sr-only">{diasAntes(dias)}</span>
              </span>
            </span>
          </>
        )}
      </span>
      <span
        className={cn(
          "flex-none max-md:w-30 max-md:text-right",
          cae?.festivo ? "text-warning font-semibold" : "text-muted-foreground",
        )}
      >
        {cae ? `${cae.semana} ${cae.dia}` : dias == null ? "Sin fecha" : ejemplo ? null : diasAntes(dias)}
      </span>
      {edita ? (
        <span className="flex items-center gap-2 max-md:order-2">
          <MasMenos
            nombre={`${nombre}, días antes`}
            valor={dias ?? 0}
            max={MAX_DIAS}
            onCambiar={(nuevo) => onCambiar({ dias_antes_limite: dias == null ? DIAS_DE_PARTIDA : nuevo })}
          >
            <CampoEntero
              nombre={`${nombre}, días antes de entregar`}
              valor={dias}
              max={MAX_DIAS}
              onCambiar={(nuevo) => onCambiar({ dias_antes_limite: nuevo })}
            />
          </MasMenos>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-11 md:size-9"
            aria-label={`Quitar: ${nombre}`}
            onClick={onQuitar}
          >
            <X aria-hidden="true" />
          </Button>
        </span>
      ) : (
        <span className="max-md:order-2" />
      )}
    </li>
  );
}
