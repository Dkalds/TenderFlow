"""Informe mensual de costes y SLO: mide, compara con el mes anterior y lo envía.

``docs/COSTES.md`` y ``docs/sli-slo.md`` pedían una revisión mensual a mano que no
se hacía: las facturas seguían «por medir» meses después. Lo que se puede medir
sin nadie delante lo mide este job, una vez al mes, desde
``mantenimiento-mensual.yml``.

**Lo que no se puede medir sale como «sin medir», con el motivo.** Nunca se estima
ni se rellena con cero: un cero en una tabla de costes se lee como gratis.

Cada informe queda en ``registros_mantenimiento`` con el mes que cierra, y de ahí
sale la comparación del siguiente. Se guarda antes de enviarlo: si falla el correo,
el run sale en rojo y relanzarlo reescribe el mismo mes.

CLI::

    python -m scheduler.jobs.informe_mensual
"""

from __future__ import annotations

import html
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from config import settings
from db import cambios_solos as sql_cambios
from db import informe_mensual as sql
from db import registros_mantenimiento as registros
from db.repositories import examen_nivel1, modelos_llm
from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository
from llm.catalogo import familia_de
from observability import alerts
from observability.logging import configure_logging, get_logger
from scheduler import relecturas
from scheduler.jobs.cambios_solos import FLAGS
from scheduler.reprocesos import protegidas, terminado
from scheduler.rescate_turnos import EVENTO_RELANZADO, TURNOS, Turno
from services import muestra_tecnologias, recalibracion_verdad
from services.bateria_modelos import BATERIAS
from services.examen_nivel1 import controles_por_pareja, parejas_aptas
from services.modelos_llm import degradado
from shared.github_actions import RunDeWorkflow, listar_runs
from shared.numeric import formatear_numero
from shared.outbound_http import pinned_https_request

log = get_logger(__name__)

#: Los SLO de ``docs/sli-slo.md`` son a 30 días, y ``ops_events`` guarda 30.
VENTANA_DIAS = 30

#: Workflows cuyo tiempo de runner se suma: los programados que más gastan.
_WORKFLOWS_CARGADOS = (
    "scrape-daily.yml",
    "pliegos.yml",
    "ml-scoring.yml",
    "ml-entrenar.yml",
    "nivel1.yml",
    "healthcheck.yml",
    "reprocesos.yml",
)
_MAX_PAGINAS_DE_RUNS = 5


@dataclass(frozen=True)
class Metrica:
    """Una línea del informe. ``valor`` es ``None`` si no se pudo medir."""

    clave: str
    nombre: str
    valor: float | None
    unidad: str = ""
    objetivo: str = ""
    #: ``None``: no tiene objetivo, o no se midió.
    cumple: bool | None = None
    nota: str = ""


def _mes_cerrado(ahora: datetime) -> datetime:
    """El último instante del mes anterior a ``ahora``."""
    return ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0) - timedelta(seconds=1)


def _pct(parte: int, total: int) -> float | None:
    return round(parte / total * 100, 1) if total else None


def _con_minimo(valor: float | None, minimo: float) -> bool | None:
    return None if valor is None else valor >= minimo


def _con_maximo(valor: float | None, maximo: float) -> bool | None:
    return None if valor is None else valor <= maximo


def _base_de_datos(ahora: datetime) -> list[Metrica]:
    desde = ahora - timedelta(days=VENTANA_DIAS)
    ok, total = sql.pasadas_de_ingesta(desde)
    exito = _pct(ok, total)
    hueco = sql.mayor_hueco_de_ingesta_horas(desde, ahora)
    con_importe, abiertas = sql.cobertura_de_importe()
    cobertura = _pct(con_importe, abiertas)
    return [
        Metrica("bd_mb", "Tamaño de la base", round(sql.tamano_bd_bytes() / 1_048_576), "MB"),
        Metrica(
            "pipeline_ok_pct",
            "Ingestas correctas",
            exito,
            "%",
            "≥ 95 %",
            _con_minimo(exito, 95),
            f"{ok} de {total}",
        ),
        Metrica(
            "frescura_peor_h",
            "Mayor tiempo sin una ingesta correcta",
            None if hueco is None else round(hueco, 1),
            "h",
            "≤ 36 h",
            _con_maximo(hueco, 36),
            "" if hueco is not None else "ninguna ingesta correcta en la ventana",
        ),
        Metrica(
            "importe_pct",
            "Licitaciones abiertas con importe",
            cobertura,
            "%",
            "≥ 80 %",
            _con_minimo(cobertura, 80),
        ),
    ]


def _runs_desde(
    repo: str, workflow: str, token: str, desde: datetime
) -> list[RunDeWorkflow] | None:
    """Todos los runs de ``workflow`` creados desde ``desde``; ``None`` si GitHub no contesta."""
    runs: list[RunDeWorkflow] = []
    for pagina in range(1, _MAX_PAGINAS_DE_RUNS + 1):
        leidos = listar_runs(repo, workflow, token=token, cuantos=100, pagina=pagina, desde=desde)
        if leidos is None:
            return None
        runs += leidos[1]
        if pagina * 100 >= leidos[0]:
            break
    return runs


def _turnos_sin_run(
    turno: Turno, runs: Sequence[RunDeWorkflow], desde: datetime, ahora: datetime
) -> tuple[int, int]:
    """``(sin ningún run, total)`` de los turnos de ``turno`` ya cerrados.

    Se mira turno a turno: dos pasadas en uno no compensan el que se perdió.
    """
    periodo = timedelta(hours=turno.cada_horas)
    primero, abierto = turno.inicio(desde) + periodo, turno.inicio(ahora)
    con_run = {turno.inicio(datetime.fromisoformat(r["created_at"])) for r in runs}
    cerrados = [primero + periodo * i for i in range((abierto - primero) // periodo)]
    return sum(t not in con_run for t in cerrados), len(cerrados)


def _turnos(ahora: datetime) -> list[Metrica]:
    desde = ahora - timedelta(days=VENTANA_DIAS)
    scrape = next(t for t in TURNOS if t.workflow == "scrape-daily.yml")
    runs = _runs_desde(
        os.environ.get("GITHUB_REPOSITORY", ""),
        scrape.workflow,
        os.environ.get("GITHUB_TOKEN", ""),
        desde,
    )
    perdidos, total = (None, 0) if runs is None else _turnos_sin_run(scrape, runs, desde, ahora)
    vigia = registros.ultimo(registros.VIGIA, solo_ok=True)
    return [
        Metrica(
            "turnos_perdidos",
            "Turnos de scrape-daily sin ningún run",
            perdidos,
            "",
            "≤ 5 %",
            _con_maximo(perdidos, total * 0.05),
            "GitHub no contestó" if perdidos is None else f"de {total}",
        ),
        Metrica(
            "pasadas_scrape",
            "Pasadas completas de scrape-daily",
            # Un refresco de las vistas por pasada completa.
            sql.eventos_desde("mv_canonicas_refresh", desde),
            nota="incluye las lanzadas a mano y las repetidas",
        ),
        Metrica(
            "turnos_relanzados",
            "Turnos relanzados por el vigía",
            sql.eventos_desde(EVENTO_RELANZADO, desde),
            nota=(
                "ninguna ronda buena del vigía: sin token o con uno que no vale"
                if vigia is None
                else f"última ronda del vigía: {vigia.registrado_at:%Y-%m-%d %H:%M} UTC"
            ),
        ),
    ]


def _simulacro(ahora: datetime) -> list[Metrica]:
    ultimo = registros.ultimo(registros.SIMULACRO)
    bueno = registros.ultimo(registros.SIMULACRO, solo_ok=True)
    dias = None if bueno is None else (ahora - bueno.registrado_at).days
    maximo = registros.SIMULACRO_MAX_DIAS
    if ultimo is None:
        nota = "no hay ninguno registrado"
    elif ultimo.ok:
        nota = "el último fue bueno"
    else:
        nota = "el último falló: " + "; ".join(map(str, ultimo.datos.get("fallos") or []))
    copias = (ultimo.datos.get("copias_supabase") or {}) if ultimo else {}
    recientes = {"recientes": 1.0, "viejas": 0.0, "ninguna": 0.0}.get(str(copias.get("estado")))
    return [
        Metrica(
            "simulacro_dias",
            "Días desde el último simulacro de restauración bueno",
            dias,
            "",
            f"≤ {maximo}",
            False if dias is None else dias <= maximo and bool(ultimo and ultimo.ok),
            nota,
        ),
        Metrica(
            "simulacro_min",
            "Duración de ese simulacro",
            round(bueno.duracion_s / 60, 1) if bueno and bueno.duracion_s else None,
            "min",
        ),
        Metrica(
            "copias_supabase",
            "Copias de Supabase de las últimas 48 h",
            recientes,
            "",
            "1 (sí)",
            None if recientes is None else recientes == 1.0,
            str(copias.get("ultima") or copias.get("motivo") or "sin simulacro que lo mirara"),
        ),
    ]


def _reparaciones() -> list[Metrica]:
    estados = {p.clave: p.estado() for p in protegidas().values()}
    empezadas = {clave: e for clave, e in estados.items() if e is not None}
    notas = [
        f"{clave}: descartada, {e.contadas} sin arreglar"
        if e.descartada
        else f"{clave}: {e.sin_arreglar} de {e.contadas}"
        for clave, e in empezadas.items()
    ]
    return [
        Metrica(
            "reparaciones_apartadas",
            "Filas que una reparación no pudo arreglar",
            sum(e.sin_arreglar for e in empezadas.values()) if empezadas else None,
            nota="; ".join(notas) or "ninguna ha empezado",
        )
    ]


def _relecturas() -> list[Metrica]:
    estados = {
        n: relecturas.estado(n) for n in (relecturas.PLACSP, relecturas.TED, relecturas.PSCP)
    }
    empezadas = {nombre: e for nombre, e in estados.items() if e is not None and e.en_curso}

    def por_tramo(cuentas: dict[str, dict[str, int]]) -> str:
        return "; ".join(
            f"{nombre}: {', '.join(f'{tramo} ({n})' for tramo, n in sorted(cuenta.items()))}"
            for nombre, cuenta in cuentas.items()
            if cuenta
        )

    faltan = por_tramo({nombre: e.ausentes for nombre, e in empezadas.items()})
    repetidos = por_tramo({nombre: e.repetidos for nombre, e in empezadas.items()})
    fallos = por_tramo({nombre: e.fallos for nombre, e in empezadas.items()})
    notas = []
    for nombre, e in empezadas.items():
        if e.descartada:
            va = f"descartada en {e.en_curso}"
        else:
            va = "terminada" if terminado(nombre) else f"va por {e.en_curso}"
        saltados = f", saltados {', '.join(e.saltados)}" if e.saltados else ""
        notas.append(f"{nombre}: {va}{saltados}")
    return [
        Metrica(
            "relecturas_ausentes",
            "Expedientes que la fuente publica y no están en la base",
            sum(sum(e.ausentes.values()) for e in empezadas.values()) if empezadas else None,
            # PLACSP repite en cada ZIP lo que cambió ese mes.
            nota=faltan and f"uno puede contar en varios meses; {faltan}",
        ),
        Metrica(
            "relecturas_sin_corregir",
            "Expedientes y filas que la relectura leyó y no pudo corregir",
            sum(sum(e.repetidos.values()) + sum(e.fallos.values()) for e in empezadas.values())
            if empezadas
            else None,
            nota="; ".join(
                f"{que}, {cuales}"
                for que, cuales in (
                    ("con varias filas sin lote", repetidos),
                    ("con fallos", fallos),
                )
                if cuales
            ),
        ),
        Metrica(
            "relecturas_sin_leer",
            "Tramos de la fuente que no se pudieron releer",
            sum(len(e.saltados) + e.descartada for e in empezadas.values()) if empezadas else None,
            nota="; ".join(notas) or "ninguna ha empezado",
        ),
    ]


def _cambios_solos() -> list[Metrica]:
    encendidas = 0
    notas = []
    for flag in FLAGS:
        vigente = sql_cambios.vigente(flag)
        encendidas += vigente is True
        ultimo = registros.leer(registros.CAMBIO, flag)
        if ultimo is None:
            nota = "sin cambios del proceso"
        elif ultimo.datos["encendida"] is not vigente:
            nota = "la lleva una persona"
        else:
            nota = f"{ultimo.datos['motivo']}, el {ultimo.registrado_at:%Y-%m-%d}"
        estado = {True: "encendida", False: "apagada", None: "con reparto a mano"}[vigente]
        notas.append(f"{flag}: {estado} ({nota})")
    return [
        Metrica(
            "cambios_solos",
            f"Funciones que se encienden solas, encendidas (de {len(FLAGS)})",
            encendidas,
            # La variable vive en la API y este informe corre en Actions: no la ve.
            nota="; ".join(notas) + ". Una variable *_LECTURA en la API manda sobre su flag",
        )
    ]


def _verdad_del_dato(cierre: datetime) -> list[Metrica]:
    guardados = recalibracion_verdad.estados()
    fuera = [f"{n} desde el {e.fuera_desde}" for n, e in guardados.items() if e.fuera_desde]
    ajustados = [
        f"{n} ajustado el {e.aflojado} porque cambió el corpus"
        for n, e in guardados.items()
        if e.aflojado and e.aflojado >= f"{cierre:%Y-%m}"
    ]
    return [
        Metrica(
            "umbrales_fuera",
            "Comprobaciones del dato fuera de su límite",
            len(fuera) if guardados else None,
            "",
            "0",
            not fuera if guardados else None,
            "; ".join(fuera + ajustados)
            or ("" if guardados else "la auditoría no ha guardado nada"),
        )
    ]


def _modelos_ia() -> list[Metrica]:
    filas = modelos_llm.listar()
    titulares = {f.tarea: f for f in filas if f.titular_desde and f.estado == "apto"}
    notas = [
        f"{tarea}: {f.modelo} ({f.medida or 0:.2f})"
        + (", acierta menos que el anterior" if degradado(f) else "")
        for tarea, f in sorted(titulares.items())
    ]
    familias = {
        familia.prefijo
        for f in filas
        if f.tarea == "etiquetado"
        and f.estado != "descartado"
        and (familia := familia_de(f.modelo))
    }
    if len(familias) < 2:
        notas.append("sin dos familias: no se crean etiquetas nuevas")
    if filas:
        notas.append(f"última prueba, el {max(f.evaluado_at for f in filas):%Y-%m-%d}")
    return [
        Metrica(
            "tareas_ia_con_modelo",
            f"Tareas de IA con un modelo que aprueba (de {len(BATERIAS)})",
            len(titulares),
            "",
            f"{len(BATERIAS)}",
            len(titulares) == len(BATERIAS),
            "; ".join(notas),
        )
    ]


def _clasificador_ti() -> list[Metrica]:
    from db.model_registry import get_active
    from services.ml.nivel1_ciclo import montar_examen, que_falta
    from services.ml.senal_clasificador import MODEL_NAME

    lecturas = examen_nivel1.controles()
    examen, activa = montar_examen(), get_active(MODEL_NAME)
    aptas, faltas = parejas_aptas(lecturas), que_falta(examen)
    notas = [f"sirve la v{activa['version']}" if activa else "no sirve ninguna versión"]
    notas.append(f"leen {', '.join(aptas)}" if aptas else "ninguna pareja aprueba el control")
    notas += [
        f"{pareja}, control «{clase}»: {c.aciertos} de {c.con_consenso} (de {c.leidos} leídos)"
        for pareja, clases in sorted(controles_por_pareja(lecturas).items())
        if pareja not in aptas
        for clase, c in clases.items()
    ]
    notas += faltas.values()
    notas += [
        f"{c['fuente']}: {c['con_pliego']} de {c['poblacion']} con pliego"
        for c in examen_nivel1.cobertura()
    ]
    return [
        Metrica(
            "examen_ti",
            "Pliegos con respuesta en el examen de «¿es TI?»",
            len(examen.golden),
            cumple=not faltas,
            objetivo="los que pide el gate, y etiquetas para entrenar",
            nota="; ".join(notas),
        )
    ]


def _etiquetas_tecnologia(ahora: datetime) -> list[Metrica]:
    leido = muestra_tecnologias.ventana(ahora.date())
    total, apagadas = leido.total, TecnologiasKeywordsRepository().apagados()
    aciertos = sum(a for a, _ in total.etiquetas.values())
    n = sum(t for _, t in total.etiquetas.values())
    completas, ultima = leido.semanas_completas, max(leido.casos, default=None)
    notas = [
        f"{len(completas)} semanas de {muestra_tecnologias.SEMANAS} con al menos "
        f"{muestra_tecnologias.MIN_CASOS} contratos",
        f"{total.casos} contratos en total, leídos por una pareja que aprueba su control",
    ]
    if ultima:
        notas.append(f"la semana del {ultima}, {leido.casos[ultima]} contratos")
    notas += [f"{f}: {a} de {t}" for f, (a, t) in sorted(total.fuentes.items())]
    notas.append(f"{total.dudosas} sin acuerdo entre lectores")
    if not leido.aptos:
        notas.append("ninguna pareja aprueba el control de esta pregunta: no se apaga nada")
    notas += [
        f"{pareja}, control «{clase}»: {c.aciertos} de {c.con_consenso} (de {c.leidos} leídos)"
        for pareja, clases in sorted(leido.controles.items())
        for clase, c in clases.items()
    ]
    if apagadas:
        lista = sorted(f"{tec}:{kw} ({donde})" for (tec, kw), donde in apagadas.items())
        notas.append(f"palabras apagadas: {', '.join(lista)}")
    al_dia = bool(completas) and (
        ahora.date() - date.fromisoformat(completas[-1]) <= timedelta(weeks=3)
    )
    return [
        Metrica(
            "etiquetas_correctas",
            "Etiquetas de tecnología correctas",
            round(100 * aciertos / n, 1) if n else None,
            "%",
            objetivo="una muestra completa cada semana",
            cumple=al_dia,
            nota="; ".join(notas),
        ),
        Metrica(
            "sap_sin_mencion",
            "Etiquetas SAP quitadas porque nadie lo nombra",
            sql.suma_eventos_desde("sap_sin_mencion", ahora - timedelta(days=VENTANA_DIAS)),
        ),
    ]


def _fichas() -> list[Metrica]:
    ultima = registros.ultimo(registros.CALIDAD_FICHAS)
    if ultima is None:
        nota = "aún no se ha medido"
    else:
        d = ultima.datos
        lectores = "; ".join(f"{k}: {v} %" for k, v in sorted(d["por_lector"].items()))
        nota = (
            f"{d['comparadas']} fichas con pesos oficiales, el {ultima.registrado_at:%Y-%m-%d}; "
            f"{d['contradichos']} hechos que no se enseñan porque contradicen al anuncio"
            + (f"; {lectores}" if lectores else "")
        )
    return [
        Metrica(
            "fichas_pesos_pct",
            "Pesos del anuncio que trae la ficha del pliego",
            None if ultima is None else ultima.datos["medida"],
            "%",
            "no baja más de 5 puntos",
            None if ultima is None or ultima.datos["medida"] is None else ultima.ok,
            nota,
        )
    ]


def _gasto_llm(cierre: datetime) -> list[Metrica]:
    """El acumulado mensual de Redis, que caduca a los 40 días: por eso el día 2."""
    from llm.budget import BudgetGuard

    tope = settings.LLM_BUDGET_USD_MONTHLY
    gasto = 0.0
    if settings.REDIS_URL:
        gasto = BudgetGuard(daily_limit_usd=0, monthly_limit_usd=0, clock=cierre.timestamp).spent(
            "monthly"
        )
    medido = gasto > 0
    return [
        Metrica(
            "llm_usd",
            "Gasto LLM del mes",
            round(gasto, 2) if medido else None,
            "USD",
            f"≤ {tope:.0f} USD",
            gasto <= tope if medido else None,
            # Con Redis caído o vaciado también sale 0: no se afirma que fuera gratis.
            "sin el etiquetado de scrape-daily, que no comparte Redis"
            if medido
            else "sin acumulado en Redis",
        )
    ]


def _minutos_de_runner(repo: str, token: str, desde: datetime) -> float | None:
    segundos = 0.0
    for workflow in _WORKFLOWS_CARGADOS:
        runs = _runs_desde(repo, workflow, token, desde)
        if runs is None:
            return None
        for run in runs:
            inicio = run["run_started_at"]
            if run["status"] == "completed" and inicio:
                fin = datetime.fromisoformat(run["updated_at"])
                segundos += (fin - datetime.fromisoformat(inicio)).total_seconds()
    return round(segundos / 60)


def _github(ahora: datetime) -> list[Metrica]:
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
    desde = ahora - timedelta(days=VENTANA_DIAS)
    por_resultado = {
        r: listar_runs(repo, "smoke.yml", token=token, cuantos=1, desde=desde, conclusion=r)
        for r in ("success", "failure")
    }
    bien, mal = por_resultado["success"], por_resultado["failure"]
    sondeos = None if bien is None or mal is None else bien[0] + mal[0]
    minutos = _minutos_de_runner(repo, token, desde)
    return [
        Metrica(
            "sondeo_ok_pct",
            "Sondeos de producción correctos",
            _pct(bien[0], sondeos) if bien and sondeos else None,
            "%",
            nota="GitHub no contestó" if sondeos is None else f"{sondeos} sondeos en el periodo",
        ),
        Metrica(
            "runner_min",
            "Reloj de los workflows programados",
            minutos,
            "min",
            nota="GitHub no contestó"
            if minutos is None
            else "no se facturan mientras el repositorio sea público",
        ),
    ]


def _vercel(cierre: datetime) -> list[Metrica]:
    token, equipo = settings.VERCEL_TOKEN.get_secret_value(), settings.VERCEL_TEAM_ID
    nombre = "Factura de Vercel"
    if not token or not equipo:
        return [Metrica("vercel_usd", nombre, None, nota="falta VERCEL_TOKEN o VERCEL_TEAM_ID")]
    desde = cierre.replace(day=1, hour=0, minute=0, second=0)
    hasta = cierre + timedelta(seconds=1)
    with pinned_https_request(
        "GET",
        "https://api.vercel.com/v1/billing/charges"
        f"?teamId={equipo}&from={desde:%Y-%m-%dT%H:%M:%SZ}&to={hasta:%Y-%m-%dT%H:%M:%SZ}",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "outvey"},
        timeout_seconds=60,
        allowed_hosts=frozenset({"api.vercel.com"}),
    ) as respuesta:
        respuesta.raise_for_status()
        lineas = b"".join(respuesta.iter_content()).decode().splitlines()
    # Un cargo FOCUS por línea.
    total = sum(float(json.loads(li)["BilledCost"]) for li in lineas if li.strip())
    return [Metrica("vercel_usd", nombre, round(total, 2), "USD", nota="todo el equipo")]


#: Lo que hoy no tiene de dónde medirse sin una persona. Sale en cada informe para
#: que no se confunda con «no cuesta» o con «cumple».
_SIN_FUENTE = (
    Metrica("render_usd", "Factura de Render", None, nota="su API no la expone: panel → Billing"),
    Metrica("supabase_usd", "Factura de Supabase", None, nota="panel → Organization → Billing"),
    Metrica(
        "api_p99_ms",
        "Latencia P99 de la API",
        None,
        objetivo="< 500 ms",
        nota="la mide el Prometheus privado de Render; avisa la alerta ApiLatencyP99High",
    ),
)


def medir(ahora: datetime) -> list[Metrica]:
    """Todas las líneas. Una fuente que falla sale «sin medir» y no tumba el resto."""
    cierre = _mes_cerrado(ahora)
    fuentes: tuple[tuple[str, Callable[[], list[Metrica]]], ...] = (
        ("Base de datos", lambda: _base_de_datos(ahora)),
        ("Turnos", lambda: _turnos(ahora)),
        ("Simulacro", lambda: _simulacro(ahora)),
        ("Reparaciones de datos", _reparaciones),
        ("Relecturas de la fuente", _relecturas),
        ("Cambios que se encienden solos", _cambios_solos),
        ("Verdad del dato", lambda: _verdad_del_dato(cierre)),
        ("Modelos de IA", _modelos_ia),
        ("Clasificador de informática", _clasificador_ti),
        ("Etiquetas de tecnología", lambda: _etiquetas_tecnologia(ahora)),
        ("Fichas de pliego", _fichas),
        ("Gasto LLM", lambda: _gasto_llm(cierre)),
        ("GitHub Actions", lambda: _github(ahora)),
        ("Vercel", lambda: _vercel(cierre)),
    )
    metricas: list[Metrica] = []
    for nombre, fuente in fuentes:
        try:
            metricas += fuente()
        except Exception as exc:
            log.warning("informe_mensual_fuente_fallida", fuente=nombre, error=str(exc)[:200])
            # Con objetivo incumplido: que una fuente propia no conteste se mira.
            metricas.append(
                Metrica(nombre, nombre, None, cumple=False, nota=f"falló: {type(exc).__name__}")
            )
    return [*metricas, *_SIN_FUENTE]


def _numero(valor: float | None) -> str:
    if valor is None:
        return "sin medir"
    return formatear_numero(valor, decimales=1).removesuffix(",0")


def _filas(metricas: Sequence[Metrica], anterior: dict[str, float]) -> list[tuple[str, ...]]:
    filas: list[tuple[str, ...]] = []
    for m in metricas:
        antes = anterior.get(m.clave)
        cambio = (
            f"{'+' if m.valor >= antes else '-'}{_numero(abs(m.valor - antes))}"
            if m.valor is not None and antes is not None
            else "—"
        )
        valor = _numero(m.valor) + (f" {m.unidad}" if m.unidad and m.valor is not None else "")
        estado = {True: "Bien", False: "FUERA", None: ""}[m.cumple]
        filas.append((m.nombre, valor, cambio, m.objetivo, estado, m.nota))
    return filas


_CABECERA = ("Medida", "Valor", "Cambio", "Objetivo", "Estado", "Nota")


def componer(
    periodo: str, metricas: Sequence[Metrica], anterior: registros.Registro | None
) -> tuple[str, str, str]:
    """``(asunto, texto, html)`` del correo."""
    fuera = [m for m in metricas if m.cumple is False]
    asunto = f"Outvey {periodo}: " + (
        f"{len(fuera)} fuera de objetivo" if fuera else "todo dentro de objetivo"
    )
    comparado = (
        f"Comparado con {anterior.periodo}." if anterior else "Primer informe: sin comparar."
    )
    intro = (
        f"Informe mensual de costes y SLO. El gasto es el de {periodo}; el resto, los "
        f"{VENTANA_DIAS} días hasta la fecha del envío. {comparado}"
    )
    filas = _filas(metricas, (anterior.datos.get("metricas") or {}) if anterior else {})
    # Lo que hay que mirar, arriba.
    filas.sort(key=lambda f: f[4] != "FUERA")
    texto = "\n".join(
        [intro, ""] + [" | ".join(c for c in f if c and c != "—") for f in filas] + [""]
    )
    celda = 'style="padding:6px 10px;border-bottom:1px solid #ddd;text-align:left"'
    cuerpo = "".join(
        "<tr>" + "".join(f"<td {celda}>{html.escape(c)}</td>" for c in f) + "</tr>" for f in filas
    )
    encabezado = "".join(f"<th {celda}>{c}</th>" for c in _CABECERA)
    documento = (
        f"<p>{html.escape(intro)}</p>"
        '<table style="border-collapse:collapse;font-size:14px">'
        f"<tr>{encabezado}</tr>{cuerpo}</table>"
    )
    return asunto, texto, documento


def main(ahora: datetime | None = None) -> int:
    configure_logging()
    momento = ahora or datetime.now(UTC)
    periodo = f"{_mes_cerrado(momento):%Y-%m}"
    anterior = registros.ultimo(registros.INFORME, antes_de=periodo)
    metricas = medir(momento)
    asunto, texto, documento = componer(periodo, metricas, anterior)
    registros.registrar(
        registros.INFORME,
        periodo,
        ok=all(m.cumple is not False for m in metricas),
        datos={
            "metricas": {m.clave: m.valor for m in metricas if m.valor is not None},
            "fuera_de_objetivo": [m.clave for m in metricas if m.cumple is False],
            "sin_medir": [m.clave for m in metricas if m.valor is None],
        },
    )
    destinatario = settings.ALERT_EMAIL_TO
    enviado = bool(destinatario) and alerts.enviar_email_transaccional(
        to_addr=destinatario,
        subject=asunto,
        texto=texto,
        html=documento,
        tags=("informe-mensual",),
        tipo="informe_mensual",
    )
    # Solo recuentos: el log del repositorio es público y el informe no.
    log.info("informe_mensual", periodo=periodo, medidas=len(metricas), enviado=enviado)
    return 0 if enviado else 1


if __name__ == "__main__":
    raise SystemExit(main())
