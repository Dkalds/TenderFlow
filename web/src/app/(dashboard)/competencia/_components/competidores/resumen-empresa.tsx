"use client";

/**
 * La empresa elegida, de un vistazo: qué ha ganado, con qué, para quién, qué se le acaba
 * y cómo te ha ido contra ella. De aquí se pasa al análisis completo o a compararla con otra.
 */

import Link from "next/link";

import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { SeguirBoton } from "@/components/seguir-boton";
import { Button, buttonVariants } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { useScopedHref } from "@/lib/filters";
import { llevarA } from "@/lib/llevar-a";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { drillDownIds } from "../../_hooks/competidores-tabla";
import type { Competencia } from "../../_hooks/use-competencia";
import { nombreEmpresa } from "../../_lib/nombre-empresa";
import type { Empresa } from "../../_lib/preguntas";
import {
  bajaDe,
  dondeGana,
  fraseClave,
  frenteALaMedia,
  hrefAnalisis,
  ID_MAPA,
  ID_RESUMEN,
  ordenDeTecnologias,
  RESUMEN_DEBAJO,
  sumaPublicada,
} from "../../_lib/resumen-empresa";
import { diaCorto } from "../../_lib/tramo";
import { Comparacion, ElegirRival } from "./comparacion";
import { Apartado, ConQueGana, Dato } from "./piezas";
import { Actividad, ContraTi, SeLeAcaba } from "./resumen-apartados";

const ORGANOS = 3;

export function ResumenEmpresa({ competencia, className }: { competencia: Competencia; className?: string }) {
  const { elegida, rival, eligiendo } = competencia;
  return (
    <aside
      aria-label="Resumen de la empresa elegida"
      aria-live="polite"
      className={cn(SUPERFICIE_PANEL, "text-card-foreground p-5", className)}
    >
      {!elegida ? (
        <ResumenCargando />
      ) : eligiendo ? (
        <ElegirRival nombre={elegida.corto} onCancelar={() => competencia.setEligiendo(false)} />
      ) : rival ? (
        <Comparacion competencia={competencia} a={elegida} b={rival} />
      ) : (
        <Resumen competencia={competencia} empresa={elegida} />
      )}
    </aside>
  );
}

function ResumenCargando() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-6 w-48" />
      <Skeleton className="h-4 w-40" />
      <Skeleton className="h-40 w-full" />
      <Skeleton className="h-20 w-full" />
      <Skeleton className="h-10 w-full" />
    </div>
  );
}

function Resumen({ competencia, empresa }: { competencia: Competencia; empresa: Empresa }) {
  const { data, metrica, tramo, propios, movimientos } = competencia;
  const ids = drillDownIds(empresa);
  // El análisis abre con el mismo ámbito y el mismo periodo que se está mirando.
  const conAmbito = useScopedHref();
  const href = hrefAnalisis(empresa, { enfoque: competencia.enfoque, periodo: competencia.clave });
  const baja = bajaDe(empresa);
  const donde = dondeGana(empresa.nombre, data?.heatmap_ccaa ?? []);
  const ultimo = data?.ultimos?.find((c) => c.empresa === empresa.nombre);
  const frente = (valor: string) => (tramo.antes && data?.anterior ? `${valor} ${tramo.antes}` : null);
  const novedades = (movimientos?.senales ?? []).filter((s) => ids.includes(s.empresa_id));

  return (
    <>
      <Pista contenido={empresa.nombre}>
        <h3
          id={ID_RESUMEN}
          tabIndex={-1}
          className="font-display text-tf-title font-semibold text-balance outline-none"
        >
          {nombreEmpresa(empresa.nombre)}
        </h3>
      </Pista>
      <p className="text-tf-body text-muted-foreground tf-tnum">
        N.º {formatNumber(empresa.puesto)} de {formatNumber(data?.total_empresas)} por{" "}
        {metrica === "importe" ? "importe" : "contratos"}
        {empresa.importe ? ` · ${formatPercent(empresa.cuota)} de cuota` : ""}
        {ids.length > 1 ? ` · suma ${formatNumber(ids.length)} identidades` : ""}
      </p>
      <p className="text-tf-lede mt-2.5 mb-2.5 font-medium text-pretty">
        {fraseClave(empresa, tramo.antes, nombreCortoOrgano)}
      </p>

      <dl>
        <Dato
          rotulo="Adjudicado"
          valor={sumaPublicada(empresa.importe)}
          // Ganó algo, pero sin importe publicado: «nada» no sería verdad.
          nota={
            empresa.anterior?.count && !empresa.anterior.importe
              ? null
              : frente(empresa.anterior?.importe ? formatCompactCurrency(empresa.anterior.importe) : "nada")
          }
        />
        <Dato
          rotulo="Contratos"
          valor={formatNumber(empresa.count)}
          nota={frente(empresa.anterior?.count ? formatNumber(empresa.anterior.count) : "ninguno")}
        />
        <Dato
          rotulo="Baja media"
          valor={baja == null ? "Pocos datos" : formatPercent(baja)}
          nota={
            baja == null
              ? `${formatNumber(empresa.comparables)} ${empresa.comparables === 1 ? "contrato comparable" : "contratos comparables"}`
              : frenteALaMedia(baja, data && bajaDe(data))
          }
        />
        {empresa.ultima ? (
          <Dato
            rotulo="Último"
            valor={diaCorto(empresa.ultima)}
            nota={ultimo?.organo ? nombreCortoOrgano(ultimo.organo) : null}
          />
        ) : null}
        {donde ? <Dato rotulo="Dónde" valor={donde.valor} nota={donde.nota} /> : null}
      </dl>

      <Actividad meses={data?.meses ?? []} actividad={empresa.actividad ?? []} />
      <ConQueGana
        titulo="Con qué gana"
        partes={(empresa.tecnologias ?? []).map((t) => ({
          valor: t.valor,
          peso: t.count,
          cifra: formatNumber(t.count),
        }))}
        orden={ordenDeTecnologias(data)}
      />

      {empresa.organos?.length ? (
        <Apartado titulo="Quién le compra">
          <ul>
            {empresa.organos.slice(0, ORGANOS).map((organo) => (
              <li key={organo.valor} className="flex justify-between gap-3">
                <Pista contenido={organo.valor}>
                  <span className="truncate">{nombreCortoOrgano(organo.valor)}</span>
                </Pista>
                <span className="tf-tnum flex-none">{sumaPublicada(organo.importe)}</span>
              </li>
            ))}
          </ul>
        </Apartado>
      ) : null}

      {novedades.length ? (
        <Apartado titulo="Novedades de 30 días">
          <ul>
            {novedades.map((s) => (
              <Pista key={`${s.tipo}-${s.titulo}`} contenido={s.detalle}>
                <li>
                  {s.titulo}
                  {s.fecha ? <span className="text-muted-foreground">, {diaCorto(s.fecha)}</span> : null}
                </li>
              </Pista>
            ))}
          </ul>
        </Apartado>
      ) : null}

      {ids.length ? (
        <>
          <SeLeAcaba ids={ids} tecnologia={propios.tecnologia} />
          <ContraTi ids={ids} />
        </>
      ) : null}

      <div className="mt-4 grid grid-cols-2 gap-2">
        {href ? (
          <Link href={conAmbito(href)} className={cn(buttonVariants(), "col-span-2 h-11")}>
            Ver análisis completo
          </Link>
        ) : (
          <>
            <p className="text-tf-body text-muted-foreground col-span-2">
              Esta adjudicataria aún no está resuelta a una empresa del maestro, así que no tiene análisis.
            </p>
            <Link
              href={`/competencia?vista=empresas&q=${encodeURIComponent(empresa.nombre)}`}
              className={cn(buttonVariants({ variant: "outline" }), "col-span-2 h-11")}
            >
              Buscarla en Empresas
            </Link>
          </>
        )}
        {ids.length ? (
          <SeguirBoton
            targetType="empresa"
            targetId={String(ids[0])}
            equivalentes={ids.map(String)}
            icono="ojo"
            nombreAccesible="visible"
            textos={{ seguir: "Vigilar", siguiendo: "Vigilada" }}
            clases={{
              base: "",
              activo: cn(buttonVariants({ variant: "secondary" }), "h-11 md:h-10"),
              inactivo: cn(buttonVariants({ variant: "outline" }), "h-11 md:h-10"),
            }}
          />
        ) : null}
        <Button
          variant="outline"
          className={cn("h-11 md:h-10", !ids.length && "col-span-2")}
          onClick={() => {
            competencia.setEligiendo(true);
            // El botón está al pie y la tarjeta encoge: sin el salto no se vería qué toca hacer. En
            // estrecho se va al mapa, que es donde se elige la otra.
            const destino = window.matchMedia(RESUMEN_DEBAJO).matches ? ID_MAPA : ID_RESUMEN;
            requestAnimationFrame(() => llevarA(destino));
          }}
        >
          Comparar
        </Button>
      </div>
    </>
  );
}
