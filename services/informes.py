"""Informe de pipeline semanal por organización (T6).

Qué es
------
Lo que el equipo vería si abriera Dirección un lunes por la mañana, en un
correo: cuántas oportunidades hay en cada estado, qué vence en los próximos
catorce días, qué se ganó y qué se perdió en la semana, y cuántas entraron
nuevas. Con el PDF adjunto, que es lo que se lleva a un comité.

De dónde salen las cifras
-------------------------
De las mismas consultas que la pantalla, y **no** de consultas nuevas:
``PursuitRepository.metric_rows`` para el embudo y los cierres,
``deadline_rows`` para los vencimientos. Es deliberado: dos caminos para la
misma cifra acaban dando dos cifras, y entonces el correo y la pantalla se
contradicen delante del cliente.

Universo, ventana y fecha del dato (ADR-014)
--------------------------------------------
:class:`InformeSemanal` los lleva como campos y el render los imprime. Un
informe con cifras y sin decir sobre qué se calcularon es un informe que
alguien leerá como si dijera otra cosa — y el destinatario de éste es
precisamente quien decide con él.

Lo que NO hace
--------------
- **No mide aperturas ni clics.** Misma regla que `web/src/lib/analytics.ts`:
  no hay píxel de seguimiento ni enlaces envueltos. Saber quién abrió un correo
  no cambia ninguna decisión del producto y sí cambia lo que hay que contarle a
  un cliente sobre qué se registra.
- **No envía.** Construye y renderiza; quien envía es
  ``scheduler/jobs/informes_programados.py``. Separarlo es lo que permite
  probar el render sin tocar el correo.
- **No inventa un informe vacío.** Una organización sin oportunidades devuelve
  un informe con ``vacio=True`` y el job no lo manda: un correo semanal que
  dice «nada» todas las semanas es la forma más rápida de que lo filtren.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from html import escape
from typing import TYPE_CHECKING, Any

from services.email_html import (
    LINEA,
    PINO,
    SECUNDARIO,
    TABLA,
    TINTA,
    chip,
    contar,
    documento,
    enlace_pie,
    fecha_legible,
    nombre_en_correo,
    parrafo,
    seccion,
)
from shared.dates import a_fecha, hoy_peninsular, plazo_presentacion
from shared.dto import VistaInformeOut
from shared.numeric import formatear_euros

if TYPE_CHECKING:
    # Solo para las anotaciones: el módulo importa `db/` dentro de cada función.
    from db.repositories.report_schedules import ProgramacionInforme, ProgramacionRow
    from services.direccion_prevision import ObjetivoAnual

#: Ventana del informe. Siete días: es un informe **semanal**, y una ventana
#: más larga escondería que una semana fue mala detrás de la anterior.
DIAS_VENTANA = 7

#: Horizonte de vencimientos. Catorce días y no siete: con siete, un plazo que
#: cae el octavo día no aparece en ningún informe hasta que quedan seis, y
#: preparar una oferta lleva más de seis.
DIAS_VENCIMIENTO = 14

#: Estados que sacan una oportunidad del embudo abierto. Espejo de
#: `_ESTADOS_TERMINALES_SQL` en `db/repositories/pursuits.py`.
ESTADOS_CERRADOS: frozenset[str] = frozenset({"won", "lost", "withdrawn"})


@dataclass(frozen=True, slots=True)
class Vencimiento:
    """Un plazo que cae dentro del horizonte."""

    licitacion_id: str
    titulo: str
    fecha: str
    dias: int
    responsable: str | None = None


@dataclass(slots=True)
class InformeSemanal:
    """El informe de una organización, listo para renderizar.

    ``universo``, ``ventana`` y ``fecha_dato`` no son decoración: los exige
    ADR-014 y el render los imprime en el pie del correo y en la cabecera del PDF.
    """

    organization_id: int
    organizacion: str
    generado_en: datetime
    desde: date
    hasta: date

    abiertas_por_estado: dict[str, int] = field(default_factory=dict)
    nuevas: int = 0
    ganadas: int = 0
    perdidas: int = 0
    #: Cerradas que no ganó nadie: el órgano las declaró desiertas o las anuló.
    desiertas: int = 0
    importe_ganado: float = 0.0
    vencimientos: list[Vencimiento] = field(default_factory=list)
    #: El año natural frente a su objetivo, con la cuenta de Dirección.
    anio: ObjetivoAnual | None = None
    #: En cuánto acabaría el año. ``None`` cuando el Resultado de Dirección tampoco lo dice:
    #: sin cierres suficientes, con el objetivo cumplido o sin nada previsto que sumar.
    fin_previsto_eur: float | None = None
    #: Presentadas que nadie ha cerrado todavía. Foto de hoy, sin ventana.
    presentadas_sin_resultado: int = 0

    @property
    def abiertas(self) -> int:
        return sum(self.abiertas_por_estado.values())

    @property
    def vacio(self) -> bool:
        """Sin nada que contar. El job no envía estos y lo deja en `ops_events`."""
        return (
            self.abiertas == 0
            and self.nuevas == 0
            and self.ganadas == 0
            and self.perdidas == 0
            and self.desiertas == 0
            and not self.vencimientos
        )

    @property
    def universo(self) -> str:
        return (
            f"Oportunidades de la organización {self.organization_id}, todas las fuentes. "
            "Los cierres de la semana cuentan el día en que se registran; los del año, el de su fecha."
        )

    @property
    def ventana(self) -> str:
        return f"Del {self.desde.isoformat()} al {self.hasta.isoformat()} (UTC)."

    @property
    def fecha_dato(self) -> str:
        return self.generado_en.strftime("%Y-%m-%d %H:%M UTC")

    @property
    def asunto(self) -> str:
        return f"Informe semanal de pipeline · {self.organizacion} · {self.hasta.isoformat()}"


def construir(
    organization_id: int,
    *,
    organizacion: str = "",
    ahora: datetime | None = None,
) -> InformeSemanal:
    """Arma el informe leyendo las mismas consultas que la pantalla."""
    from db.repositories.pursuits import PursuitRepository
    from services.direccion import (
        MINIMO_POR_CORTE,
        Ventana,
        _cerradas,
        _pendientes_de_resultado,
    )
    from services.previsto_mensual import anio_de
    from services.pursuits_metricas import sin_adjudicatario

    instante = (ahora or datetime.now(UTC)).astimezone(UTC)
    # Días **completos**: la ventana acaba ayer, no hoy.
    #
    # Con `hasta = hoy` y los dos extremos inclusivos, `hoy - 7` abarcaba ocho
    # fechas y lo cerrado en la costura salía en dos informes seguidos.
    # Estrechar `desde` a `hoy - 6` arreglaba el solape y abría un agujero peor:
    # el informe se genera por la mañana, así que lo que se cierre esa misma
    # tarde no lo ve el informe de hoy —ya salió— ni el de la semana que viene,
    # cuya ventana empieza mañana. Desaparecía de la serie para siempre.
    #
    # Cerrando en ayer, las ventanas son contiguas y ninguna incluye un día que
    # todavía está pasando.
    hasta = instante.date() - timedelta(days=1)
    desde = hasta - timedelta(days=DIAS_VENTANA - 1)

    repo = PursuitRepository()
    # Sin ventana: el embudo abierto es un stock, no un flujo. Acotarlo por
    # `identified_at` contaría sólo las oportunidades nacidas esta semana y
    # daría un pipeline mucho menor del que el equipo tiene delante.
    filas = repo.metric_rows(organization_id)
    registros = repo.registro_de_cierres(organization_id)

    informe = InformeSemanal(
        organization_id=organization_id,
        organizacion=nombre_en_correo(organizacion) or f"organización {organization_id}",
        generado_en=instante,
        desde=desde,
        hasta=hasta,
    )

    for fila in filas:
        estado = str(fila.get("status") or "desconocido")
        if estado not in ESTADOS_CERRADOS:
            informe.abiertas_por_estado[estado] = informe.abiertas_por_estado.get(estado, 0) + 1

        identificada = a_fecha(fila.get("identified_at"))
        if identificada is not None and desde <= identificada <= hasta:
            informe.nuevas += 1

        # El día en que se registró, no el del cierre: una adjudicación de hace un
        # mes apuntada ayer no estaba en el informe de entonces, y por su fecha
        # tampoco entraría en este ni en ninguno.
        cerrada = a_fecha(registros.get(int(fila["pursuit_id"])) or fila.get("closed_at"))
        if cerrada is None or not (desde <= cerrada <= hasta):
            continue
        resultado = str(fila.get("outcome") or "")
        if resultado == "won":
            informe.ganadas += 1
            informe.importe_ganado += float(fila.get("awarded_amount_eur") or 0.0)
        elif sin_adjudicatario(fila):
            informe.desiertas += 1
        elif resultado == "lost":
            informe.perdidas += 1

    hoy = hoy_peninsular(instante)
    informe.vencimientos = _vencimientos(repo, organization_id, instante)
    informe.anio = anio = anio_de(organization_id, filas, hoy)
    # Las condiciones de `fraseDelAnio` (web, `direccion/_lib/cumbre.ts`).
    if (
        anio.previsto_eur
        and anio.falta_eur != 0
        and len(_cerradas(filas, Ventana())) >= MINIMO_POR_CORTE
    ):
        informe.fin_previsto_eur = anio.fin_previsto_eur
    informe.presentadas_sin_resultado = _pendientes_de_resultado(filas, hoy)[0]
    return informe


def _vencimientos(repo: Any, organization_id: int, instante: datetime) -> list[Vencimiento]:
    """Plazos de la organización dentro del horizonte, del más próximo al último.

    Se reutiliza ``deadline_rows`` para mantener una sola definición de «plazo
    de una oportunidad abierta», pero **acotada en SQL**. Filtrarla en Python,
    que es como nació, dejaba la sección vacía para cualquier organización
    cuyos pursuits cayeran fuera de las primeras ``limit`` filas del corpus:
    el ``LIMIT`` ordena por ``p.id`` sobre todos los tenants, así que los
    equipos creados más tarde se quedaban sin la sección más accionable del
    informe, sin error en ninguna parte y con el agravante de leer las mismas
    5.000 filas una vez por organización en la misma pasada.
    """
    hoy = hoy_peninsular(instante)
    limite = hoy + timedelta(days=DIAS_VENCIMIENTO)
    salida: list[Vencimiento] = []
    for fila in repo.deadline_rows(
        organization_id=organization_id, desde=hoy.isoformat(), hasta=limite.isoformat()
    ):
        # De las dos fechas gana la más próxima: las dos son compromisos, y el
        # informe avisa del primero que llega.
        plazo = plazo_presentacion(fila.get("fecha_limite"), hoy=hoy, ahora=instante)
        candidatas = (None if plazo.vencido else plazo.fecha, a_fecha(fila.get("next_action_due")))
        proximas = [f for f in candidatas if f and hoy <= f <= limite]
        if not proximas:
            continue
        fecha = min(proximas)
        salida.append(
            Vencimiento(
                licitacion_id=str(fila.get("licitacion_id") or ""),
                titulo=str(fila.get("titulo") or fila.get("licitacion_id") or "Sin título"),
                fecha=fecha.isoformat(),
                dias=(fecha - hoy).days,
                responsable=str(fila.get("responsible_email") or "") or None,
            )
        )
    salida.sort(key=lambda v: (v.fecha, v.licitacion_id))
    return salida


# ── Render ──────────────────────────────────────────────────────────────────


def _filas_estado(informe: InformeSemanal) -> list[dict[str, Any]]:
    from services.novedades import NOMBRE_FASE

    return [
        {"Estado": NOMBRE_FASE.get(estado, estado), "Oportunidades": n}
        for estado, n in sorted(informe.abiertas_por_estado.items(), key=lambda kv: -kv[1])
    ]


def _datos_del_anio(informe: InformeSemanal) -> list[tuple[str, int | str, str]]:
    """``(rótulo, cifra, nota)`` de cómo va el año; vacío si no hay nada que decir."""
    datos: list[tuple[str, int | str, str]] = []
    anio = informe.anio
    fin = informe.fin_previsto_eur
    if anio and (anio.objetivo_eur or anio.ganado_eur or fin or anio.ganadas_sin_importe):
        notas = []
        if anio.objetivo_eur and anio.pct is not None:
            # Con algo por ganar no es el 100 %, aunque redondee a eso.
            pct = min(round(anio.pct * 100), 99) if anio.falta_eur else round(anio.pct * 100)
            notas.append(f"{pct} % de {formatear_euros(anio.objetivo_eur)}")
        if anio.ganadas_sin_importe:
            notas.append(f"{contar(anio.ganadas_sin_importe, 'ganada', 'ganadas')} sin importe")
        datos = [("Ganado", formatear_euros(anio.ganado_eur), " · ".join(notas))]
        if fin:
            datos.append(("Acabarías en", formatear_euros(fin), "con lo que hay abierto"))
    if informe.presentadas_sin_resultado:
        datos.append(("Presentadas sin resultado", informe.presentadas_sin_resultado, ""))
    return datos


def _titulo_del_anio(informe: InformeSemanal) -> str:
    return f"Así va {hoy_peninsular(informe.generado_en).year}"


def _filas_vencimiento(informe: InformeSemanal) -> list[dict[str, Any]]:
    return [
        {
            "Expediente": v.licitacion_id,
            "Título": v.titulo[:90],
            "Vence": v.fecha,
            "Días": v.dias,
            "Responsable": v.responsable or "sin asignar",
        }
        for v in informe.vencimientos
    ]


def _vence_html(v: Vencimiento, *, hoy: date, base_url: str | None, primera: bool) -> str:
    from services.email_digest import enlace_ficha

    cuando = "Hoy" if v.dias == 0 else contar(v.dias, "día", "días")
    datos = [
        fecha_legible(date.fromisoformat(v.fecha), hoy),
        v.responsable or "sin asignar",
        v.licitacion_id,
    ]
    url = enlace_ficha({"id_externo": v.licitacion_id}, base_url)
    titulo = f'<span style="font-weight:600">{escape(v.titulo)}</span>'
    if url:
        titulo = f'<a href="{escape(url)}" style="color:{TINTA};text-decoration:none">{titulo}</a>'
    borde = "" if primera else f"border-top:1px solid {LINEA};"
    return (
        f'<tr><td valign="top" style="{borde}padding:12px 14px 12px 0;white-space:nowrap">'
        f'{chip(cuando, v.dias)}</td> <td width="100%" style="{borde}padding:12px 0">{titulo}'
        f'<div style="font-size:13px;color:{SECUNDARIO}">'
        f"{escape(' · '.join(d for d in datos if d))}</div></td></tr>"
    )


def _barra_html(fase: str, n: int, maximo: int) -> str:
    return (
        f'<tr><td style="padding:6px 14px 6px 0;white-space:nowrap">{escape(fase)}</td> '
        f'<td width="100%" style="padding:6px 0">{TABLA} width="{max(n * 100 // maximo, 2)}%">'
        f'<tr><td bgcolor="{PINO}" style="background:{PINO};height:10px;border-radius:4px;'
        'font-size:0;line-height:0">&nbsp;</td></tr></table></td> '
        f'<td align="right" style="padding:6px 0 6px 14px;font-weight:600">{n}</td></tr>'
    )


def _dato_html(rotulo: str, n: int | str, nota: str = "") -> str:
    celda = f"border-top:1px solid {LINEA};padding:7px 0"
    detalle = f' <span style="color:{SECUNDARIO}">· {escape(nota)}</span>' if nota else ""
    return (
        f'<tr><td style="{celda}">{rotulo}</td> <td align="right" style="{celda}">'
        f'<span style="font-weight:600">{n}</span>{detalle}</td></tr>'
    )


def _periodo(informe: InformeSemanal) -> str:
    """«del 24 al 30 de diciembre», con el mes de los dos extremos si cambia."""
    hasta = fecha_legible(informe.hasta, informe.hasta)
    desde = fecha_legible(informe.desde, informe.hasta)
    if informe.desde.month == informe.hasta.month:
        desde = str(informe.desde.day)
    return f"del {desde} al {hasta}"


def render_html(
    informe: InformeSemanal,
    *,
    url_baja: str | None = None,
    base_url: str | None = None,
    con_pdf: bool = True,
) -> str:
    """El cuerpo del correo: lo que vence, cómo va el año, el embudo abierto y la semana.

    Lo que vence va primero porque es lo único que pide hacer algo. Con ``base_url``
    cada plazo enlaza su ficha. Sin imágenes, y por tanto sin píxel de seguimiento
    (ver la cabecera del módulo).
    """
    hoy = hoy_peninsular(informe.generado_en)
    vencen = "".join(
        _vence_html(v, hoy=hoy, base_url=base_url, primera=i == 0)
        for i, v in enumerate(informe.vencimientos)
    )
    fases = _filas_estado(informe)
    maximo = max((f["Oportunidades"] for f in fases), default=1)
    barras = "".join(_barra_html(f["Estado"], f["Oportunidades"], maximo) for f in fases)
    adjudicado = (
        f"{formatear_euros(informe.importe_ganado)} adjudicados" if informe.importe_ganado else ""
    )
    semana = (
        _dato_html("Nuevas", informe.nuevas)
        + _dato_html("Ganadas", informe.ganadas, adjudicado)
        + _dato_html("Perdidas", informe.perdidas)
        + (_dato_html("Desiertas o anuladas", informe.desiertas) if informe.desiertas else "")
    )
    anio = "".join(_dato_html(*dato) for dato in _datos_del_anio(informe))
    cuerpo = (
        seccion(f"Vence en los próximos {DIAS_VENCIMIENTO} días", len(informe.vencimientos))
        + (f'{TABLA} width="100%">{vencen}</table>' if vencen else parrafo("Ningún plazo."))
        + (
            seccion(_titulo_del_anio(informe))
            + f'{TABLA} width="100%" style="margin-top:8px">{anio}</table>'
            if anio
            else ""
        )
        + seccion("Pipeline abierto", informe.abiertas)
        + (f'{TABLA} width="100%" style="margin-top:6px">{barras}</table>' if barras else "")
        + seccion("Esta semana")
        + f'{TABLA} width="100%" style="margin-top:8px">{semana}</table>'
    )
    pie = [
        f"{escape(informe.universo)} {escape(informe.ventana)} Dato a {escape(informe.fecha_dato)}.",
        f"{'El PDF adjunto lleva lo mismo. ' if con_pdf else ''}"
        "Outvey no registra si abres este correo ni en qué haces clic.",
    ]
    if url_baja:
        pie.append(enlace_pie("Dejar de recibir este informe", url_baja))
    return documento(
        "Informe semanal de pipeline",
        intro=f"{informe.organizacion} · {_periodo(informe)}",
        cuerpo=cuerpo,
        pie="<br>".join(pie),
    )


def render_pdf(informe: InformeSemanal) -> bytes:
    """El adjunto: lo mismo que el correo en tablas, con el universo en la cabecera."""
    from services.pdf_tabular import construir_pdf_secciones

    anio = [
        {"Dato": rotulo, "Valor": f"{n} · {nota}" if nota else str(n)}
        for rotulo, n, nota in _datos_del_anio(informe)
    ]
    return construir_pdf_secciones(
        informe.asunto,
        [
            *([(_titulo_del_anio(informe), anio)] if anio else []),
            ("Pipeline abierto por estado", _filas_estado(informe)),
            (f"Vence en los próximos {DIAS_VENCIMIENTO} días", _filas_vencimiento(informe)),
        ],
        subtitulo=f"{informe.universo} {informe.ventana} Dato a {informe.fecha_dato}.",
        pie=(
            f"Resumen: {informe.abiertas} abiertas · {informe.nuevas} nuevas · "
            f"{informe.ganadas} ganadas · {informe.perdidas} perdidas"
            + (f" · {informe.desiertas} desiertas o anuladas." if informe.desiertas else ".")
        ),
    )


def nombre_pdf(informe: InformeSemanal) -> str:
    return f"informe-pipeline-{informe.organization_id}-{informe.hasta.isoformat()}.pdf"


# ── Programación (T6): el día, la hora y a quién ────────────────────────────


def leer_programacion(user_id: int, organization_id: int | None) -> ProgramacionInforme:
    """La programación de la organización, o los valores por defecto.

    Devuelve algo siempre, también cuando no hay fila: el formulario necesita
    enseñar «lunes a las 07:00, apagado» en vez de un hueco, y crear la fila al
    abrir la pantalla dejaría filas huérfanas de quien sólo pasó a mirar.

    Exige rol de Dirección (`exigir_direccion`): el informe habla del trabajo
    del equipo y quién lo recibe lo decide quien puede ver esa pantalla.
    """
    from db.repositories import report_schedules
    from services.direccion import direccion_resuelta

    with direccion_resuelta(user_id, organization_id) as resuelta:
        fila = report_schedules.get(resuelta)
        if fila is None:
            return {
                "organization_id": resuelta,
                "tipo": "pipeline_semanal",
                "activo": False,
                "dia_semana": 0,
                "hora_utc": 7,
                "destinatarios": None,
                "ultimo_envio_at": None,
                "ultimo_estado": None,
            }
        return fila


def vista_previa(user_id: int, organization_id: int | None) -> VistaInformeOut:
    """El informe que saldría ahora, con la misma cuenta que el correo."""
    from db.connection import lecturas_agrupadas
    from services.direccion import direccion_resuelta

    with direccion_resuelta(user_id, organization_id) as resuelta, lecturas_agrupadas():
        informe = construir(resuelta)
    anio = informe.anio
    return VistaInformeOut(
        organization_id=resuelta,
        abiertas=informe.abiertas,
        vencen=len(informe.vencimientos),
        dias_vencimiento=DIAS_VENCIMIENTO,
        nuevas=informe.nuevas,
        ganadas=informe.ganadas,
        importe_ganado=informe.importe_ganado,
        perdidas=informe.perdidas,
        desiertas=informe.desiertas,
        presentadas_sin_resultado=informe.presentadas_sin_resultado,
        anio=hoy_peninsular(informe.generado_en).year,
        objetivo_eur=anio.objetivo_eur if anio else None,
        ganado_anio_eur=anio.ganado_eur if anio else 0,
        ganadas_sin_importe=anio.ganadas_sin_importe if anio else 0,
        fin_previsto_eur=informe.fin_previsto_eur,
        vacio=informe.vacio,
    )


def guardar_programacion(
    user_id: int,
    organization_id: int | None,
    *,
    activo: bool,
    dia_semana: int,
    hora_utc: int,
    destinatarios: list[str] | None,
) -> ProgramacionRow:
    """Alta o edición. Exige rol de Dirección, igual que la lectura."""
    from db.repositories import report_schedules
    from services.direccion import direccion_resuelta

    limpios = [c.strip() for c in (destinatarios or []) if c and c.strip()]
    with direccion_resuelta(user_id, organization_id) as resuelta:
        return report_schedules.guardar(
            resuelta,
            activo=activo,
            dia_semana=dia_semana,
            hora_utc=hora_utc,
            destinatarios=limpios or None,
        )
