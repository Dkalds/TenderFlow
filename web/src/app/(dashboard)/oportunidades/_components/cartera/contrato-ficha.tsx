"use client";

/** El contrato elegido: cuándo empieza y acaba, cuándo se espera el siguiente concurso y qué le ha pasado. */
import Link from "next/link";
import { Check, ExternalLink } from "lucide-react";
import { diaYMes, Loseta } from "@/components/pursuits/pursuit-piezas";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { buttonVariants } from "@/components/ui/button";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import { type ContratoCartera, plazoRestante, urgenciaCartera } from "@/lib/cartera";
import { urlHttp } from "@/lib/url-http";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { haTerminado, mesYAnio, pideRenovacion, relicitacionDe } from "../../_lib/contratos";
import { PrepararRenovacion } from "../preparar-renovacion";
import { CarteraEventos } from "./cartera-eventos";
import { Matiz, OrigenFin } from "./origen-fin";
import { PreavisoProrroga } from "./preaviso-prorroga";

export function ContratoFicha({
  contrato,
  hoy,
  conOrgano = false,
}: {
  contrato: ContratoCartera;
  hoy: string;
  /** Abierta dentro de su fila, el órgano ya está justo encima. */
  conOrgano?: boolean;
}) {
  const { fecha_fin_efectiva: fin, prorrogas_aplicadas: prorrogas } = contrato;
  const nombre = contrato.titulo ?? contrato.licitacion_id;
  const ganada = `/oportunidades/${contrato.pursuit_id}`;
  const expediente = urlHttp(contrato.url);
  const esAhora = pideRenovacion(contrato, hoy);
  const urgencia = urgenciaCartera(contrato);
  const fecha = fin ? diaYMes(fin) : null;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <Loseta
          arriba={fecha?.dia ?? "\u2014"}
          abajo={fecha?.mes ?? "fin"}
          frase={plazoRestante(contrato)}
          tono={esAhora ? "hoy" : urgencia === "vencido" ? "pasado" : urgencia === "pronto" ? "cerca" : "neutro"}
        />
        <div className="min-w-0 flex-1 basis-48">
          {conOrgano ? (
            <>
              <h3 className="font-display text-tf-title leading-tight font-semibold text-pretty">
                {contrato.organo_contratacion ?? "Órgano sin publicar"}
              </h3>
              <Link
                href={ganada}
                className="text-tf-body text-muted-foreground hover:text-foreground mt-0.5 line-clamp-2 underline-offset-4 hover:underline"
              >
                {nombre}
              </Link>
            </>
          ) : (
            <h3 className="text-tf-lede leading-tight font-semibold text-pretty">
              <Link href={ganada} className="underline-offset-4 hover:underline">
                {nombre}
              </Link>
            </h3>
          )}
        </div>
        {contrato.renovacion_pursuit_id ? (
          <Link
            href={`/oportunidades/${contrato.renovacion_pursuit_id}`}
            className={cn(buttonVariants({ variant: "tinted" }), "max-md:h-11 max-sm:w-full")}
          >
            <Check aria-hidden="true" />
            Ver su renovación
          </Link>
        ) : (
          <PrepararRenovacion
            key={contrato.id}
            carteraId={contrato.id}
            licitacionVigente={contrato.licitacion_id}
            titulo={nombre}
            // Con el nuevo concurso a la vista, es la acción de la ficha.
            variant={esAhora ? "default" : "outline"}
            size="default"
            className="max-md:h-11 max-sm:w-full"
          />
        )}
      </div>

      <VidaDelContrato contrato={contrato} hoy={hoy} />

      {contrato.preaviso_prorroga ? <PreavisoProrroga key={contrato.id} preaviso={contrato.preaviso_prorroga} /> : null}

      <p className="text-tf-body text-muted-foreground mt-5 flex flex-wrap gap-x-5 gap-y-1">
        <span>
          {contrato.importe_adjudicado == null ? (
            "Sin importe adjudicado"
          ) : (
            <>
              <strong className="tf-tnum text-foreground font-semibold">
                {formatCompactCurrency(contrato.importe_adjudicado)}
              </strong>{" "}
              adjudicado
            </>
          )}
        </span>
        <span>
          {prorrogas === 0
            ? "Sin prórrogas aplicadas"
            : prorrogas === 1
              ? "1 prórroga aplicada"
              : `${prorrogas} prórrogas aplicadas`}
        </span>
        {expediente ? (
          // Al expediente en PLACSP, nunca al documento: los enlaces directos a
          // pliegos llevan tokens rotativos y caducan.
          <a
            href={expediente}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary inline-flex items-center gap-1.5 font-medium underline-offset-4 hover:underline"
          >
            Expediente
            <ExternalLink className="size-3.5 flex-none" aria-hidden="true" />
            <AvisoPestanaNueva />
          </a>
        ) : null}
      </p>

      <details className="mt-3">
        <summary className="text-tf-body text-muted-foreground hover:text-foreground w-fit cursor-pointer font-medium max-md:py-2">
          Cronología del contrato
        </summary>
        <div className="mt-3 pl-1">
          {/* `key` por contrato: al cambiar se remonta con su propio estado de
              carga en vez de enseñar los eventos del anterior. */}
          <CarteraEventos key={contrato.id} carteraId={contrato.id} />
        </div>
      </details>
    </div>
  );
}

const PUNTO = {
  hecho: "border-primary bg-primary",
  ahora: "border-sol bg-sol",
  luego: "border-input bg-card",
} as const;

function VidaDelContrato({ contrato, hoy }: { contrato: ContratoCartera; hoy: string }) {
  const {
    fecha_inicio: inicio,
    fecha_fin_efectiva: fin,
    relicitacion_desde: desde,
    relicitacion_hasta: hasta,
  } = contrato;
  const terminado = haTerminado(contrato, hoy);
  const concurso = relicitacionDe(contrato, hoy);
  const enMarcha = contrato.renovacion_pursuit_id != null;
  // Sin fecha de inicio solo consta que empezó si ya ha terminado; si no, no se sabe.
  const empezado = inicio ? inicio <= hoy : terminado;
  return (
    <ol aria-label="Vida del contrato" className="mt-6 grid grid-cols-3">
      <Paso titulo={empezado ? "Empezó" : inicio ? "Empieza" : "Inicio"} estado={empezado ? "hecho" : "luego"} sigue>
        {inicio ? fechaCorta(inicio) : "Sin fecha"}
      </Paso>
      <Paso
        titulo="Nuevo concurso"
        // «Hecho» solo si se ha preparado: que haya pasado su ventana, que es estimada, no dice que saliera.
        estado={enMarcha ? "hecho" : pideRenovacion(contrato, hoy) ? "ahora" : "luego"}
        sigue
      >
        {enMarcha
          ? "En marcha"
          : !desde || !hasta
            ? "Sin estimar"
            : concurso === "ya"
              ? `Se espera ya, hasta ${mesYAnio(hasta)}`
              : concurso === "pasada"
                ? `Se esperaba hasta ${mesYAnio(hasta)}`
                : `Desde ${mesYAnio(desde)} hasta ${mesYAnio(hasta)}`}
        {desde && hasta && !enMarcha ? (
          <Matiz
            que="Nuevo concurso,"
            texto="estimación"
            explicacion={`Entre el ${fechaCorta(desde)} y el ${fechaCorta(hasta)}: de 6 a 3 meses antes del fin.`}
          />
        ) : null}
      </Paso>
      <Paso titulo={terminado ? "Terminó" : "Termina"} estado={terminado ? "hecho" : "luego"}>
        {fin ? fechaCorta(fin) : "Sin fecha de fin"}
        <OrigenFin origen={contrato.fecha_fin_origen} />
      </Paso>
    </ol>
  );
}

function Paso({
  titulo,
  estado,
  sigue = false,
  children,
}: {
  titulo: string;
  estado: keyof typeof PUNTO;
  sigue?: boolean;
  children: React.ReactNode;
}) {
  return (
    <li className="relative min-w-0 pt-6 pr-2">
      {sigue ? (
        <span
          aria-hidden="true"
          className={cn("absolute inset-x-0 top-1.5 h-1", estado === "hecho" ? "bg-primary" : "bg-border")}
        />
      ) : null}
      <span aria-hidden="true" className={cn("absolute top-0 left-0 size-4 rounded-full border-4", PUNTO[estado])} />
      <strong className="text-tf-body block font-semibold">{titulo}</strong>
      <span className="tf-tnum text-tf-meta text-muted-foreground flex flex-wrap items-center gap-x-1.5 gap-y-1">
        {children}
      </span>
    </li>
  );
}
