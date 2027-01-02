"""Cuánto tarda en pagar la administración de un órgano, según Hacienda.

El Ministerio de Hacienda publica cada mes el **periodo medio de pago a proveedores**
(PMP, RD 635/2014 y RD 1040/2017) de cada administración. El órgano que licita casi nunca
es esa administración: es su junta de gobierno, su alcaldía o una consejería. Aquí se
decide de quién es, con el nombre y la jerarquía que publica la fuente
(``organo_adscripcion``) y sin parecidos: o coincide entero, o no se enseña nada.

- El organismo que Hacienda mide aparte (ADIF, un servicio de salud, la informática de un
  ayuntamiento) lleva su cifra.
- Una unidad sin personalidad propia (consejería, alcaldía, dirección general) lleva la de
  su administración, ella sola y sin sus organismos.
- Un organismo, empresa o consorcio que no está con su nombre en la lista no lleva nada,
  aunque se sepa de quién cuelga. El conjunto no vale por él: en octubre de 2026 Cataluña
  pagaba a 30 días y su instituto de salud, a 46.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from db.repositories import pago_administraciones as repo
from db.repositories.pago_administraciones import EntidadPago, OrganoPublicado
from shared.dto import PagoAdministracion
from shared.geo import PROVINCIAS
from shared.texto import sin_tildes

#: El fichero de cada mes: la misma dirección desde 2020.
URL_MES = "https://www.hacienda.gob.es/cdi/pmp/publicacion-pmp-{mes}.xlsx"

#: Meses que vale el último dato. Un ayuntamiento pequeño publica cada trimestre y Hacienda
#: tarda dos meses más; con más de un año ya no dice cómo paga hoy.
MESES_VIGENTE = 12

ESTADO = "estado"

# ── Nombres ──────────────────────────────────────────────────────────────────

_NO_PALABRA_RE = re.compile(r"[^a-z0-9]+")
#: «Ejido (El)», «Zarza, La», «Hospitalet de Llobregat (L')».
_ARTICULO_AL_FINAL_RE = re.compile(
    r"^(.+?)\s*[,(]\s*(el|la|los|las|l|els|les|o|a|os|as|es|sa|ses|na|lo)['\u2019]?\s*\)?$"
)
#: «… (SAS)», «… -INSS-».
_SIGLAS_AL_FINAL_RE = re.compile(r"\s*\([^()]*\)\s*$|\s+-\s*\w+\s*-?$")
#: «S.A., S.M.E., M.P.» no es parte del nombre: cada fuente pone unas u otras.
_FORMA_AL_FINAL_RE = re.compile(
    r"(?: (?:s a(?: u)?|s l(?: u)?|s m e|m p|o a|e p e(?: l)?|f s p|a a i|a i e"
    r"|sau?|slu?|sme|mp|oa|epel?|fsp|aie))+$"
)
_FORMA_AL_PRINCIPIO_RE = re.compile(
    r"^(?:organismo autonomo|o a|oa|o aut|e p e|epe|entidad publica(?: empresarial)?|f s p"
    r"|sociedad mercantil estatal|s m e) (?:de )?"
)
#: Las abreviaturas con que Hacienda escribe sus listas.
_ABREVIATURAS = (
    (re.compile(r"^cm "), "comarca "),
    (re.compile(r"^diputacion prov "), "diputacion provincial "),
)
#: «Agencia Estatal de (la) Administración Tributaria»: cada fuente pone unas u otras.
_SIN_CONTENIDO = frozenset(
    ("a", "d", "da", "de", "del", "do", "e", "el", "i", "l", "la", "las", "les", "los")
) | {"o", "para", "per", "y"}


def _plano(nombre: str) -> str:
    return " ".join(_NO_PALABRA_RE.sub(" ", sin_tildes(nombre).lower()).split())


def normalizar(nombre: str) -> str:
    """El nombre de una entidad para compararlo: sin tildes, siglas ni forma jurídica."""
    texto = sin_tildes(nombre).lower().strip()
    if articulo := _ARTICULO_AL_FINAL_RE.match(texto):
        texto = f"{articulo[2]} {articulo[1]}"
    texto = _plano(_SIGLAS_AL_FINAL_RE.sub("", texto))
    texto = _FORMA_AL_PRINCIPIO_RE.sub("", _FORMA_AL_FINAL_RE.sub("", texto))
    for abreviatura, entera in _ABREVIATURAS:
        texto = abreviatura.sub(entera, texto)
    return texto


#: Cada comunidad, por lo que queda de su nombre al quitarle «Junta de», «Gobierno de»…
_COMUNIDADES = {
    "andalucia": "andalucia",
    "aragon": "aragon",
    "asturias": "asturias",
    "baleares": "baleares",
    "canarias": "canarias",
    "cantabria": "cantabria",
    "castilla la mancha": "castilla la mancha",
    "castilla y leon": "castilla y leon",
    "cataluna": "cataluna",
    "catalunya": "cataluna",
    "euskadi": "pais vasco",
    "extremadura": "extremadura",
    "galicia": "galicia",
    "gobierno vasco": "pais vasco",
    "illes balears": "baleares",
    "islas baleares": "baleares",
    "la rioja": "la rioja",
    "madrid": "madrid",
    "murcia": "murcia",
    "navarra": "navarra",
    "pais vasco": "pais vasco",
    "valenciana": "valenciana",
}
_GOBIERNO_RE = re.compile(
    r"^(?:comunidad autonoma|comunidad foral|comunidad|comunitat|cdad foral|c f|c|junta"
    r"|gobierno|govern|generalitat|xunta|principado|region)(?: del?)? "
)


def comunidad(nombre: str) -> str | None:
    """La comunidad autónoma que nombra el texto entero, o ``None``."""
    plano = normalizar(nombre)
    while plano not in _COMUNIDADES:
        corto = _GOBIERNO_RE.sub("", plano, count=1)
        if corto == plano:
            return None
        plano = corto
    return _COMUNIDADES[plano]


_PROVINCIA = {
    forma: sin_tildes(nombre).lower() for nombre, p in PROVINCIAS.items() for forma in p.alias
}
_LOCALES = (
    (
        "ayuntamiento",
        re.compile(
            r"^(?:(?:excmo|excelentisimo|ilmo|ilustrisimo) )?(?:ayuntamiento|ajuntament|concello) "
            r"(?P<del>del )?(?:de |d )?(?P<nombre>.+)$"
        ),
    ),
    (
        "diputacion",
        re.compile(r"^(?:diputacion|diputacio)(?: provincial| foral)? (?:de |d )?(?P<nombre>.+)$"),
    ),
    (
        "isla",
        re.compile(r"^(?:cabildo|consejo|consell) insular (?:de |d )?(?P<nombre>.+)$"),
    ),
    (
        "comarca",
        re.compile(
            r"^(?:consell comarcal|comarca)(?: del| de| d)?(?: la| el| los| les| l)? (?P<nombre>.+)$"
        ),
    ),
    ("ciudad", re.compile(r"^ciudad autonoma de (?P<nombre>.+)$")),
)


def buscable(nombre: str) -> str:
    """Lo que se compara: el tipo de administración y su nombre, o el nombre entero.

    «Diputació de Girona» y «Diputación Prov. de Gerona» son la misma; «Salamanca», a
    secas, no dice si es el ayuntamiento o la diputación.
    """
    plano = normalizar(nombre)
    for tipo, patron in _LOCALES:
        if m := patron.match(plano):
            propio = m["nombre"]
            if tipo == "diputacion":
                propio = _PROVINCIA.get(propio, propio)
            elif tipo == "ayuntamiento" and m["del"]:
                propio = f"el {propio}"
            return f"{tipo} {propio}"
    if de := comunidad(nombre):
        return f"comunidad {de}"
    return " ".join(p for p in plano.split() if p not in _SIN_CONTENIDO)


# ── De quién es un órgano ────────────────────────────────────────────────────

_RAIZ_ESTADO = "administracion general del estado"
_RAIZ_COMUNIDADES = "comunidades y ciudades autonomas"
_RAIZ_GENERALITAT = "departaments i sector public de la generalitat de catalunya"
_RAIZ_LOCAL = "entidades locales"
_RAIZ_LOCAL_PSCP = "entitats de l administracio local"
#: Sociedades, universidades, mutuas: lo que tienen encima es dónde están, no quién paga.
_RAIZ_APARTE = "otras entidades del sector publico"
_RAICES = (
    _RAIZ_ESTADO,
    _RAIZ_COMUNIDADES,
    _RAIZ_GENERALITAT,
    _RAIZ_LOCAL,
    _RAIZ_LOCAL_PSCP,
    _RAIZ_APARTE,
)

#: Una fuente sin jerarquía la escribe en el nombre: «Osakidetza - Organización Central»,
#: «Junta de Andalucía (Servicio Andaluz de Salud)».
_TRAMO_DEL_NOMBRE_RE = re.compile(r"\s+[-\u2013\u2014]\s*|\.\s+|\s*\(")

#: Cómo empieza una unidad sin personalidad propia: la paga su administración.
#: shortcut: «Presidencia de <siglas>» pasa por unidad aunque las siglas sean de una
#: sociedad, hasta que la jerarquía de la fuente la traiga como nodo aparte.
_UNIDAD_RE = re.compile(
    r"^(?:(?:el|la|de|del|excmo|excma) )*(?:ministerio|(?:vice|sub)?secretari[ao]|s g |d g "
    r"|(?:sub)?direccion|(?:sub)?director|diputad[ao] foral|junta (?:de )?(?:gobierno|govern"
    r"|contratacion|compras|delegada|central)|xunta de goberno|mesa|gabinete|(?:sub)?delegacion|jefatura|jae|saeco"
    r"|sea|intenden(?:cia|te)|seccion|mando|cuartel|estado mayor|comandancia|division|armada"
    r"|ejercito|unidad militar|servicio|area de|(?:vice)?consejer[ioa]|(?:vice)?conseller"
    r"|departament|(?:vice)?president|(?:vice)?presidencia|alcald|teniente de alcald|pleno"
    r"|concejal|regidoria|coordina(?:cion|dor)|distrito|organos? (?:directivo|de contratacion)"
    r"|gobierno|consejo de gobierno|ayuntamiento|ajuntament|concello|diputacion?|cabildo"
    r"|consell (?:comarcal|insular)|consejo insular|comarca|ciudad autonoma|comision central"
    r"|comissio central)"
)
#: Lo que delata a un organismo con cuentas propias dentro de la administración.
_ORGANISMO_RE = re.compile(
    r"\b(?:organismo|agencia|instituto|institut|museo|biblioteca|(?<!\bd g )centro|centre"
    r"|autoridad|puertos?|confederacion|fondo|mutualidad|patrimonio nacional|patronato|parque"
    r"|trafico|servi(?:cio|zo|cios) (?:\w+ )?(?:publico|de (?:salud|saude|empleo))"
    r"|servicio de emergencias|tributari[ao]s?|hospital|area (?:de salud|sanitaria)|radio"
    r"|television|consejo (?:superior|general|de seguridad)|comision nacional|defensor"
    r"|(?<!direccion economica )gerencia|xerencia|gerente|gerent"
    r"|consejo de administracion|consell d administracio)\b"
)
#: Con personalidad jurídica propia: ni siquiera la cifra del organismo que tiene encima.
_APARTE_RE = re.compile(
    r"\b(?:s a(?: u)?|s l(?: u)?|sau?|slu?|sociedad(?! digital| de la informacion)|societat"
    r"(?! digital)|empresa (?:publica|municipal|provincial|metropolitana)|fundacion"
    r"|fundacio|consorcio|consorci|universidad|universitat|mancomunidad|mancomunitat|mutua"
    r"|ente|ens|entidad|entitat|a i e|aie|camara)\b"
)


def _es_local(entidad: EntidadPago) -> bool:
    return (entidad.padre or "").startswith("local")


def _una(filas: Iterable[EntidadPago]) -> EntidadPago | None:
    """La única que queda. Dos entidades con el mismo nombre no deciden nada."""
    distintas = {f.clave: f for f in filas}
    return next(iter(distintas.values())) if len(distintas) == 1 else None


def _tramo(organo: OrganoPublicado) -> tuple[str | None, list[str]]:
    """La raíz de su jerarquía y lo que va por debajo, de abajo arriba."""
    if not organo.cadena:
        primero = _TRAMO_DEL_NOMBRE_RE.split(organo.nombre)[0]
        return None, list(dict.fromkeys([organo.nombre, primero]))
    planos = [normalizar(n) for n in organo.cadena]
    corte = next((i for i, p in enumerate(planos) if p in _RAICES), len(planos))
    raiz = planos[corte] if corte < len(planos) else None
    return raiz, [organo.nombre, *organo.cadena[:corte]]


def _propio(nodos: Sequence[str], i: int) -> str:
    """Lo que un nodo dice de sí, sin el nombre de los que tiene encima.

    «Bilbao Exhibition Centre, S.A. - Director General» es un cargo de la sociedad.
    """
    texto = f" {_plano(nodos[i])} "
    for encima in sorted(map(_plano, nodos[i + 1 :]), key=len, reverse=True):
        if texto in f" {encima} ":
            return ""
        texto = texto.replace(f" {encima} ", " ")
    return "" if _SIN_CONTENIDO.issuperset(texto.split()) else texto.strip()


def nombres_que_busca(organo: OrganoPublicado) -> list[str]:
    """Con qué nombres hay que pedir las entidades antes de :func:`elegir`."""
    _, nodos = _tramo(organo)
    return list(
        dict.fromkeys(
            [
                ESTADO,
                "comunidad cataluna",
                *(buscable(n) for n in nodos),
                # En PLACSP el municipio va sin su «Ayuntamiento de».
                *(f"ayuntamiento {normalizar(n)}" for n in nodos),
            ]
        )
    )


def elegir(organo: OrganoPublicado, filas: Sequence[EntidadPago]) -> EntidadPago | None:
    """La entidad cuya cifra vale para este órgano, o ``None`` si no consta.

    ``filas`` son las que se llaman como dice :func:`nombres_que_busca`.
    """
    raiz, nodos = _tramo(organo)
    planos = [normalizar(n) for n in nodos]
    #: Con varias administraciones del mismo nombre, la de su comunidad.
    donde = next((c for n in reversed(nodos[1:]) if (c := comunidad(n))), None)
    if raiz == _RAIZ_LOCAL_PSCP:
        donde = "cataluna"

    def conjunto(buscado: str, en: str | None = None) -> EntidadPago | None:
        return _una(
            f
            for f in filas
            if f.alcance == "conjunto" and buscado in f.nombres and en in (None, f.comunidad)
        )

    administracion: EntidadPago | None = None
    #: Cuántos nodos van por debajo de la administración. Con 0, el órgano es ella.
    debajo = len(nodos)
    if raiz == _RAIZ_ESTADO:
        administracion = conjunto(ESTADO)
    elif raiz == _RAIZ_GENERALITAT:
        administracion = conjunto("comunidad cataluna")
    elif raiz == _RAIZ_APARTE:
        # El organismo es el nombre o lo que tiene justo encima; después viene quién lo tutela.
        debajo = 2
    elif raiz == _RAIZ_LOCAL and "ayuntamientos" in planos:
        debajo = planos.index("ayuntamientos") - 1
        administracion = conjunto(f"ayuntamiento {planos[debajo]}", donde)
    else:
        for i in reversed(range(len(nodos))):
            buscado = buscable(nodos[i])
            # En lo local, la comunidad y la provincia solo dicen dónde está.
            if raiz in (_RAIZ_LOCAL, _RAIZ_LOCAL_PSCP) and buscado.startswith("comunidad "):
                continue
            if administracion := conjunto(buscado, donde if raiz else None):
                debajo = i
                break

    textos = [_propio(nodos, i) for i in range(min(debajo, len(nodos)))]
    for i, (nodo, texto) in enumerate(zip(nodos, textos, strict=False)):
        suyas = [f for f in filas if f.alcance == "entidad" and buscable(nodo) in f.nombres]
        if administracion:
            suyas = [f for f in suyas if f.padre == administracion.clave]
        elif raiz == _RAIZ_APARTE:
            suyas = [f for f in suyas if not _es_local(f) or f.comunidad == donde]
        elif any(map(_es_local, suyas)):
            # Sin administración a la vista solo vale un nombre único en España, y los
            # organismos locales se llaman igual en muchos sitios.
            return None
        if suyas:
            return _una(suyas)
        # «Gerencia de Mutua Navarra, Mutua de Accidentes» es un cargo de la que tiene encima.
        es_cargo = raiz == _RAIZ_APARTE and i == 0 and not _APARTE_RE.match(texto)
        if _APARTE_RE.search(texto) and not es_cargo:
            return None

    if administracion is None or not all(
        not t or (_UNIDAD_RE.match(t) and not _ORGANISMO_RE.search(t)) for t in textos
    ):
        return None
    return (
        _una(f for f in filas if f.alcance == "propia" and f.padre == administracion.clave)
        or administracion
    )


# ── Lo que se enseña ─────────────────────────────────────────────────────────


def _mes_mas_viejo(hoy: datetime) -> str:
    total = hoy.year * 12 + hoy.month - 1 - MESES_VIGENTE
    return f"{total // 12}-{total % 12 + 1:02d}"


def _pago(entidad: EntidadPago | None) -> PagoAdministracion | None:
    if (
        entidad is None
        or entidad.dias is None
        or entidad.periodo < _mes_mas_viejo(datetime.now(UTC))
    ):
        return None
    return PagoAdministracion(
        administracion=entidad.nombre,
        dias=entidad.dias,
        periodo=entidad.periodo,
        fuente_url=URL_MES.format(mes=entidad.periodo),
    )


def pago_de_licitacion(id_externo: str) -> PagoAdministracion | None:
    """A cuántos días paga la administración que licita este expediente."""
    organo = repo.organo_de_licitacion(id_externo)
    if organo is None:
        return None
    return _pago(elegir(organo, repo.con_nombre(nombres_que_busca(organo))))


def pagos_de_organos(organo_norms: Sequence[str]) -> list[PagoAdministracion]:
    """Lo mismo para los órganos de una ficha, sin repetir la misma administración."""
    publicados = repo.organos_publicados(organo_norms)
    filas = repo.con_nombre(
        sorted({n for suyos in publicados.values() for o in suyos for n in nombres_que_busca(o)})
    )
    entidades: dict[str, EntidadPago] = {}
    for suyos in publicados.values():
        # Un mismo nombre en dos administraciones («Consejería de Sanidad») no es ninguna,
        # tampoco si solo una de las dos tiene cifra.
        if de_este := _una(e for o in suyos if (e := elegir(o, filas))):
            entidades[de_este.clave] = de_este
    return [p for e in entidades.values() if (p := _pago(e))]
