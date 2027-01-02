"""Qué palabras de una frase se buscan, y cuándo un expediente las tiene todas.

Es **el** criterio de búsqueda por texto del producto: lo aplican la lista del
Investigador, las reglas de vigilancia (``services.watchlist_rules``), el
listado, su export y los KPIs. Hasta 2026-12 había tres: el Investigador
buscaba por raíz de palabra, la alerta que se creaba desde él comparaba la
frase entera como subcadena (medido en producción el 2026-12-26: «mantenimiento
sap», 522 expedientes en la búsqueda y 11 en su alerta; «soporte salesforce»,
20 y 0) y el listado hacía lo mismo que la alerta.

Un expediente casa con un término si su ``search_vector`` (título, descripción
y CPV) contiene esa palabra en cualquiera de sus formas, o si el **nombre del
órgano** la lleva como palabra entera. El órgano no está en ``search_vector``:
«limpieza hospital» no encontraba lo que licita un hospital que no se nombra
en el título, 1.865 de 2.922 expedientes el mismo día.

Vive en ``db/`` porque lo consumen los repositorios, que no pueden importar de
``services`` (AGENTS.md §2).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import TextClause, bindparam, text

from db.sql_fragments import FOLD_TABLE, escape_like, fold_expr
from shared.palabras_clave import FTS5_STOPWORDS

#: Términos que viajan al motor como mucho. El mismo techo que
#: ``extract_keywords``: una pregunta más larga no gana precisión con más
#: términos, gana ruido.
MAX_TERMINOS = 12

#: Palabras de petición y de relleno de una pregunta hablada. Postgres no las
#: quita («puedes», «mirar» no son *stopwords* del diccionario español) y, con
#: una consulta en la que basta casar alguno de los términos, «puede» —que está
#: en la descripción de medio corpus— arrastraba expedientes sin relación.
_RELLENO: frozenset[str] = frozenset(
    {
        "puedes",
        "puede",
        "podrías",
        "podría",
        "mirar",
        "mira",
        "mírame",
        "ver",
        "veo",
        "enseña",
        "enséñame",
        "enseñar",
        "saca",
        "sácame",
        "sacar",
        "trae",
        "tráeme",
        "traer",
        "decir",
        "cuéntame",
        "explica",
        "explícame",
        "explicar",
        "resumen",
        "resume",
        "resúmeme",
        "resumir",
        "listado",
        # Verbos con los que se pregunta por lo que dice un documento («¿qué
        # pliegos hablan de…?», «…que exijan…»). Dentro de un pasaje de pliego
        # se exigen todos los términos: con «hablan» entre ellos, ninguno casa.
        "habla",
        "hablan",
        "hablen",
        "menciona",
        "mencionan",
        "mencionen",
        "trata",
        "tratan",
        "traten",
        "dice",
        "dicen",
        "digan",
        "aparece",
        "aparecen",
        "aparezca",
        "contiene",
        "contienen",
        "contengan",
        "incluye",
        "incluyen",
        "incluyan",
        "pide",
        "piden",
        "pidan",
        "exige",
        "exigen",
        "exijan",
        "requiere",
        "requieren",
        "requieran",
        # Como «licitaciones»: nombran el corpus, no lo que se busca en él.
        "pliego",
        "pliegos",
        "existe",
        "existen",
        "han",
        "has",
        "haya",
        "hayan",
        "tenido",
        "tengan",
        "tenga",
        "salido",
        "salen",
        "sale",
        "publicado",
        "publicados",
        "publicada",
        "publicadas",
        "favor",
        "gracias",
        "hola",
        "buenas",
        "alguna",
        "algunas",
        "alguno",
        "algunos",
        "algún",
        "quién",
        "quiénes",
        "cuándo",
        "que",
        "cual",
        "cuales",
        "me",
        "te",
        "nos",
        "les",
        "ya",
        "ni",
        "mas",
        "va",
        "van",
    }
)


def plegar(texto: str) -> str:
    """Minúsculas y sin tildes, con la tabla del listado (``fold_expr``)."""
    return texto.translate(FOLD_TABLE).lower()


#: Todo lo que no es un término, ya plegado: se compara contra el token plegado
#: para que «cuántas» y «cuantas» caigan igual.
_NO_TERMINOS: frozenset[str] = frozenset(plegar(p) for p in FTS5_STOPWORDS | _RELLENO)

#: Nombran el corpus solo si abren la frase: «contratos de SAP» busca SAP;
#: «gestión de contratos» es un programa.
_CORPUS: frozenset[str] = frozenset({"contratos", "concursos", "anuncios", "convocatorias"})

#: Signos que rodean una palabra y no forman parte de ella. Los de dentro
#: («S/4HANA», «ISO-27001») se conservan: el analizador de Postgres guarda
#: «s/4hana» como un solo lexema, y partirlo en «4hana» no casa con nada.
#: Las comillas tipográficas van a propósito: son las que pega un procesador
#: de textos alrededor de una palabra.
# ruff: noqa: RUF001
_BORDES = " \t\r\n¿?¡!,.;:()[]{}«»\"'“”‘’`*"

_OPERADORES_RE = re.compile(r'"|(?:^|\s)-\w')

# ── Tilde probable ───────────────────────────────────────────────────────────

#: Terminaciones que en español llevan tilde (casi) siempre, y en las que la
#: tilde cambia la raíz del diccionario: el lematizador solo corta «-ción» o
#: «-ía» si llevan tilde. «instalación» se indexa ``instal`` e «instalacion»
#: ``instalacion``; «energía» ``energ`` y «energia» ``energi`` (medido en
#: producción el 2026-10-17). Sin la tilde, la palabra no casaba con los
#: anuncios que sí la escriben. Las «-ia» van solo con los sufijos que la llevan
#: siempre («-ería», «-logía», «-grafía»...) y unas pocas palabras: «historia»
#: con tilde sería ``histor``, la raíz de «histórico», y traería ruido.
_TILDE_PROBABLE = (
    (re.compile(r"cion$"), "ción"),
    (
        re.compile(
            r"(er|log|graf|fon|nom|metr|^auditor|^consultor|^asesor|^polic|^cirug|^energ)ia(s?)$"
        ),
        r"\1ía\2",
    ),
)
#: «-eria» sin tilde: la regla de arriba se equivocaría con ellas.
_SIN_TILDE = frozenset(
    [
        "materia",
        "materias",
        "feria",
        "ferias",
        "arteria",
        "arterias",
        "bacteria",
        "bacterias",
        "histeria",
        "miseria",
        "serie",
        "seria",
        "serias",
        "periferia",
        "criteria",
        "iberia",
        "siberia",
    ]
)


def forma_acentuada(termino: str) -> str | None:
    """``termino`` con la tilde que casi seguro le falta, o ``None``.

    Solo para palabras escritas sin ninguna tilde: si ya trae una, es la que
    quiso escribir quien busca.
    """
    if termino != plegar(termino) or termino in _SIN_TILDE:
        return None
    for patron, reemplazo in _TILDE_PROBABLE:
        acentuada = patron.sub(reemplazo, termino)
        if acentuada != termino:
            return acentuada
    return None


# ── Equivalencias controladas (catalán ↔ castellano y siglas/sinónimos TI) ──
#
# El índice ``search_vector`` usa el diccionario español de Postgres, mientras
# que ~64 % del corpus procede de la PSCP (catalán) y el dominio TI mezcla
# anglicismos y siglas cuyo plural no lematiza en español («firewall»/«firewalls»,
# «SOC» ↔ «centro de operaciones de seguridad», «CPD», «wifi»). Expandir a
# nivel de consulta es determinista, auditable y no requiere reindexar ni
# vectores. Cada grupo es simétrico: escribir cualquiera de sus formas añade las
# demás como alternativas OR dentro del mismo término.

_GRUPOS_EQUIVALENCIA: tuple[tuple[str, ...], ...] = (
    # Anglicismos TI cuyo plural no comparte raíz en el diccionario español
    ("firewall", "firewalls", "cortafuegos", "tallafocs"),
    ("switch", "switches", "conmutador", "conmutadores"),
    ("router", "routers", "enrutador", "enrutadores"),
    ("backup", "backups", "copia de seguridad", "copias de seguridad", "còpia de seguretat"),
    ("cloud", "nube", "núvol"),
    ("wifi", "wi-fi", "inalambrica", "inalámbrica", "wireless", "sense fil"),
    # Siglas y términos de oficio TI
    ("soc", "centro de operaciones de seguridad", "centre d'operacions de seguretat"),
    (
        "cpd",
        "centro de proceso de datos",
        "centro de procesos de datos",
        "centro de procesamiento de datos",
        "centre de processament de dades",
    ),
    ("helpdesk", "cau", "centro de atencion a usuarios", "mesa de servicio"),
    ("pentesting", "pentest", "pruebas de intrusion", "validacion automatizada de seguridad"),
    ("videovigilancia", "videovigilància", "cctv"),
    ("software", "programari", "programa informatico", "programa informàtic"),
    ("programa", "programari", "software"),
    ("hardware", "maquinari"),
    # Contratación pública y TI: castellano ↔ catalán (PSCP)
    ("licencia", "licencias", "llicencia", "llicència", "llicencies", "llicències"),
    ("mantenimiento", "manteniment"),
    ("suministro", "subministrament"),
    ("servicio", "servicios", "servei", "serveis"),
    ("soporte", "suport"),
    ("gestion", "gestión", "gestio", "gestió"),
    ("seguridad", "seguretat"),
    ("ciberseguridad", "ciberseguretat"),
    ("desarrollo", "desenvolupament"),
    ("implantacion", "implantación", "implantacio", "implantació"),
    ("actualizacion", "actualización", "actualitzacio", "actualització"),
    ("renovacion", "renovación", "renovacio", "renovació"),
    ("fiscalizacion", "fiscalización", "fiscalitzacio", "fiscalització"),
    ("accesibilidad", "accessibilitat"),
    ("atencion", "atención", "atencio", "atenció"),
    ("telefonica", "telefónica", "telefonica", "telefònica"),
    ("tramite", "trámite", "tramites", "trámites", "tramit", "tràmit", "tramits", "tràmits"),
    (
        "electronico",
        "electrónico",
        "electronicos",
        "electrónicos",
        "electronic",
        "electrònic",
        "electronics",
        "electrònics",
    ),
    ("horario", "horari"),
    ("policial", "policia"),
    ("red", "redes", "xarxa", "xarxes"),
    ("datos", "dades"),
    ("usuario", "usuarios", "usuari", "usuaris"),
    ("servidor", "servidores", "servidors"),
    ("virtualizacion", "virtualización", "virtualitzacio", "virtualització"),
    ("contratacion", "contratación", "contractacio", "contractació"),
    (
        "informatica",
        "informática",
        "informatico",
        "informático",
        "informatic",
        "informàtic",
        "informàtica",
    ),
)

_EQUIVALENCIAS_POR_CLAVE: dict[str, tuple[str, ...]] = {}
for _grupo in _GRUPOS_EQUIVALENCIA:
    for _forma in _grupo:
        _clave = plegar(_forma)
        if " " in _clave:
            # Solo disparamos desde términos simples (un token); las frases
            # multi-palabra del grupo son destino, no disparador de un token.
            continue
        _existentes = list(_EQUIVALENCIAS_POR_CLAVE.get(_clave, ()))
        for _otra in _grupo:
            if plegar(_otra) != _clave and _otra not in _existentes:
                _existentes.append(_otra)
        _EQUIVALENCIAS_POR_CLAVE[_clave] = tuple(_existentes)


def variantes_de(termino: str) -> tuple[str, ...]:
    """Formas equivalentes de ``termino`` (catalán, plurales TI y siglas).

    No incluye el propio ``termino`` ni ``forma_acentuada(termino)`` cuando ya
    se evalúa aparte; devuelve solo alternativas adicionales sin duplicados.
    """
    return _EQUIVALENCIAS_POR_CLAVE.get(plegar(termino), ())


# ── La frase, en términos ────────────────────────────────────────────────────


@dataclass(frozen=True)
class Terminos:
    """Una frase lista para buscarse por texto."""

    #: Los términos unidos por espacios o, con operadores, la expresión entera.
    texto: str
    #: Palabras significativas, en su orden y sin repetir. Vacío con operadores.
    palabras: tuple[str, ...] = ()
    #: Trae comillas o ``-palabra``: se respeta entera (``websearch_to_tsquery``).
    con_operadores: bool = False

    @property
    def vacio(self) -> bool:
        """No queda nada con lo que buscar."""
        return not self.palabras and not (self.con_operadores and self.texto.strip())


def _palabras(texto: str) -> tuple[str, ...]:
    """Palabras significativas de ``texto``, sin repetir y en su orden."""
    vistos: dict[str, None] = {}
    tras_termino = False
    for bruto in texto.split():
        token = bruto.strip(_BORDES).lower()
        # Una letra suelta acota («lote B», «programación en R»). Una cifra, solo
        # pegada a lo que numera («lote 2»): «dame 5 licitaciones» no la busca.
        cifra_de_nada = len(token) == 1 and token.isdigit() and not tras_termino
        signos = len(token) <= 2 and not token.isalnum() and not token.endswith("#")
        relleno = plegar(token) in (_NO_TERMINOS if vistos else _NO_TERMINOS | _CORPUS)
        tras_termino = not (cifra_de_nada or signos or relleno)
        if not tras_termino:
            continue
        vistos.setdefault(token, None)
        if len(vistos) == MAX_TERMINOS:
            break
    return tuple(vistos)


def terminos_de(frase: str) -> Terminos:
    """Los términos de ``frase``: sin palabras vacías ni de petición."""
    limpio = " ".join(frase.split())
    if _OPERADORES_RE.search(limpio):
        return Terminos(limpio, con_operadores=True)
    palabras = _palabras(limpio)
    return Terminos(" ".join(palabras), palabras)


# ── El órgano, por palabra entera ────────────────────────────────────────────

_SOLO_LETRAS_RE = re.compile(r"[a-z0-9]{3,}")


def patron_de_organo(termino: str) -> tuple[str, str] | None:
    r"""``(LIKE, regex)`` con que ``termino`` casa en el nombre de un órgano.

    La palabra entera, en singular o plural: «hospital» casa con «Hospital
    Clínico» y «Consorcio de Hospitales»; «erp» no casa con «Cuerpo Nacional».
    El ``LIKE`` es el que resuelve ``idx_lic_organo_plegado_trgm`` y descarta
    barato; la regex decide sobre lo que pasa. ``None`` si el término no puede
    ser una palabra de un nombre: menos de tres letras (sin trigrama, sin
    índice) o con signos («s/4hana»).
    """
    raiz = plegar(termino)
    if not _SOLO_LETRAS_RE.fullmatch(raiz):
        return None
    if raiz.endswith("es") and len(raiz) > 5:
        raiz = raiz[:-2]
    elif raiz.endswith("s") and len(raiz) > 3:
        raiz = raiz[:-1]
    return f"%{escape_like(raiz)}%", rf"\m{raiz}e?s?\M"


# ── El predicado ─────────────────────────────────────────────────────────────


def casa_con_todos_sql(alias: str, terminos: Terminos) -> tuple[str, list[object]]:
    """``(condición, parámetros)``: la fila tiene **todos** los términos.

    Con operadores es ``websearch_to_tsquery`` sobre ``search_vector``, sin
    mirar el órgano: quien excluye con ``-obra`` escribe una expresión, no una
    lista de palabras. Un término que el diccionario español da por palabra
    vacía («contra») no cuenta —``numnode`` = 0—, y si lo son todos no casa
    nada, en vez de casar el corpus entero.

    Con ``terminos.vacio`` no hay predicado que escribir: lo decide quien llama.
    """
    vector = f"{alias}.search_vector" if alias else "search_vector"
    if terminos.con_operadores:
        return f"{vector} @@ websearch_to_tsquery('spanish', %s)", [terminos.texto]
    plegado = fold_expr(f"{alias}.organo_contratacion" if alias else "organo_contratacion")
    condiciones = ["numnode(plainto_tsquery('spanish', %s)) > 0"]
    params: list[object] = [terminos.texto]
    for termino in terminos.palabras:
        opciones = [
            "numnode(plainto_tsquery('spanish', %s)) = 0",
            f"{vector} @@ plainto_tsquery('spanish', %s)",
        ]
        params += [termino, termino]
        if acentuada := forma_acentuada(termino):
            opciones.append(f"{vector} @@ plainto_tsquery('spanish', %s)")
            params.append(acentuada)
        for variante in variantes_de(termino):
            opciones.append(f"{vector} @@ plainto_tsquery('spanish', %s)")
            params.append(variante)
        if patron := patron_de_organo(termino):
            opciones.append(f"({plegado} LIKE %s AND {plegado} ~ %s)")
            params += patron
        condiciones.append("(" + " OR ".join(opciones) + ")")
    return "(" + " AND ".join(condiciones) + ")", params


#: Dónde busca, además, la frase tal como se escribió: lo que el diccionario no
#: encuentra (un número de expediente, una palabra a medias). Solo el listado y
#: lo que cuelga de él; una alerta avisa de lo que la búsqueda por palabras
#: enseña.
COLUMNAS_LITERALES = ("titulo", "descripcion", "organo_contratacion", "id_externo")


_SIGNOS_LITERALES_RE = re.compile(r"[\\_]|(?<!\d)%|^\s*\S*%\s*$")


def es_literal(frase: str) -> bool:
    r"""``frase`` trae una barra, un ``_`` o un ``%`` suelto: se busca tal cual.

    El de un porcentaje entre palabras («100% renovable») no cuenta: es texto
    corriente. «100%» a solas sí, o casaría cualquier «100».

    El diccionario tira esos signos, así que por palabras ``C:\100%_x`` casaba
    con ``C:100%_x``. Quien los escribe busca una ruta, un código o una cifra.
    """
    return _SIGNOS_LITERALES_RE.search(frase) is not None


def patron_literal(frase: str) -> str:
    """``frase`` plegada, con sus comodines escapados, como subcadena."""
    return f"%{escape_like(plegar(frase.strip()))}%"


def texto_libre_sql(alias: str, frase: str) -> tuple[str, list[object]]:
    """El filtro ``q`` del listado: todos los términos, o la frase tal cual.

    ``(condición, parámetros)`` sobre ``licitaciones``. Es una unión, no un
    respaldo, porque el listado pagina por cursor y cuenta en consultas
    aparte: un camino elegido según si el primero trajo filas daría totales de
    una búsqueda y páginas de otra.
    """
    prefijo = f"{alias}." if alias else ""
    patron = patron_literal(frase)
    opciones = [f"{fold_expr(prefijo + c)} LIKE %s" for c in COLUMNAS_LITERALES]
    params: list[object] = [patron] * len(COLUMNAS_LITERALES)
    terminos = terminos_de(frase)
    if not (terminos.vacio or es_literal(frase)):
        condicion, valores = casa_con_todos_sql(alias, terminos)
        opciones.append(condicion)
        params += valores
    return "(" + " OR ".join(opciones) + ")", params


def alguno_de(terminos: Terminos) -> str:
    """La expresión de ``websearch_to_tsquery`` con que puntuar lo que ya casa.

    Basta **cualquiera** de los términos o de sus variantes: con todos a la vez, lo
    que :func:`casa_con_todos_sql` admite por el órgano o por un sinónimo no puntuaría.
    """
    if terminos.con_operadores:
        return terminos.texto
    formas = [
        forma
        for termino in terminos.palabras
        for forma in (termino, forma_acentuada(termino), *variantes_de(termino))
        if forma
    ]
    return " or ".join(f'"{forma}"' for forma in formas)


def a_core(condicion: str, params: Sequence[object]) -> TextClause:
    """La misma condición como cláusula de SQLAlchemy Core.

    El texto no se reescribe, solo se le da nombre a cada ``%s``: así el listado
    y las alertas, que componen con Core, emiten el predicado de aquí y no una
    copia que se quede atrás.
    """
    trozos = condicion.split("%s")
    texto = trozos[0] + "".join(f":tq_{i}{t}" for i, t in enumerate(trozos[1:]))
    # `condicion` la escribe el código de `db/`; lo que teclea el usuario va en `params`.
    return text(texto).bindparams(  # nosemgrep: avoid-sqlalchemy-text
        *(bindparam(f"tq_{i}", valor, unique=True) for i, valor in enumerate(params))
    )
