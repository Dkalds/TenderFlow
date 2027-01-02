# El alta con el NIF: diseño

- **Fecha:** 2027-01-02
- **Estado:** aprobado por el propietario el 2027-01-02, con la lectura del registro del CCN
- **Relacionado:** CU-34, CU-51 y CU-53; el ítem «La organización no sabe quién es»
  del backlog; ADR-014 (no se afirma lo que no se sabe), ADR-032 y
  [DESIGN.md](../../../DESIGN.md)

## 1. Qué se quiere y por qué

Quien entra por primera vez escribe el NIF de su empresa y lo encuentra casi todo
puesto: qué vende, qué ha ganado, qué acredita y sus datos. Lo revisa en una
pantalla, lo confirma y llega a licitaciones que le encajan.

El propietario ha dicho que **quienes entran ya ganan contratos públicos**. Por eso
se parte de sus contratos y no de una fuente de pago.

**Sería un fracaso** que el alta escondiera licitaciones que la empresa podría
ganar, que diera por cierto algo que nadie ha comprobado, o que quien no quiere dar
el NIF no pudiera seguir.

**No son metas:** reconocer a quien nunca ha ganado nada, la facturación y los
certificados ISO, que no están en ninguna fuente pública con NIF.

## 2. Qué hay hoy

Medido en producción el 2027-01-02.

- El alta con NIF existe (CU-53), en Equipo › Empresa. Quien entra llega a Resumen,
  donde es el tercer paso de tres y se llama «Crea tu organización».
- **Lo que guarda deja fuera la mitad de lo que la empresa gana.** Del historial
  saca tecnologías, hasta cinco CPV y hasta cinco comunidades, y el Radar y la alerta
  exigen que se cumpla todo a la vez. En 1.214 empresas con cuatro contratos de
  tecnología o más, se sacó el perfil de los anteriores y se miró si cubría el último
  que ganaron:

  | Perfil | Cubre el último contrato |
  |---|---|
  | Solo tecnologías | 86,5 % |
  | Tecnologías y comunidades | 65,3 % |
  | Tecnologías y CPV | 60,4 % |
  | Las tres cosas, como hoy | 46,7 % |

- La pantalla de confirmación no enseña los CPV ni las comunidades que guarda, y
  ninguna otra deja cambiar los CPV: Equipo › Empresa solo permite quitarlos.
- El tope de cinco tecnologías importa poco: sin él, el 88,1 %. Afecta a 224 de las
  1.214 empresas.
- El certificado ENS se escribe a mano o se lee de su PDF. El domicilio y si es pyme, a
  mano.
- El [registro del CCN](https://gobernanza.ccn-cert.cni.es/certificados) publica
  3.299 sistemas con ENS. De las empresas da CIF, nombre, domicilio, web, categoría y
  caducidad: unas 2.300 sociedades. De 211 tomadas al azar, 85 no tienen contratos en
  nuestros datos.

## 3. Enfoques considerados

1. **Solo mover el alta a la entrada**, con lo que ya sabemos. Es lo más corto, pero
   sigue sin traer certificados ni domicilio.
2. **Lo anterior y el registro del CCN** (elegido). Trae gratis el certificado que más
   se pide en tecnología y reconoce a empresas que no están en nuestros contratos.
   Cuesta una tabla y una lectura semanal.
3. **Lo anterior y una fuente de pago** (eInforma, desde 40 €/mes): CNAE, empleados y
   ventas de cualquier NIF. Se aparca: quienes entran ya ganan contratos. Lo decide la
   medición de §7.

Descartadas como fuente: el registro de licitadores (ROLECSP) no muestra el NIF, y el
portal de subvenciones excluye robots en su `robots.txt`.

Para el registro del CCN se descartó consultarlo en el momento del alta: es una página
de 3,5 MB, y el alta dependería de que responda.

## 4. Cómo es

**En Resumen.** Quien solo tiene su espacio personal, y en él ninguna oportunidad ni
alerta, encuentra la pregunta en el sitio del titular, con el mapa de cierres detrás.
Mientras se pregunta no salen ni las puertas ni los primeros pasos: una sola cosa que
hacer. Quien ya trabaja en su espacio personal ve el Resumen de siempre.

```
¿Cuál es el NIF de tu empresa?
Con eso montamos casi todo.
[ B00000000        ]  [ Buscar ]     Ahora no
```

- «Buscar» abre el alta de Equipo › Empresa con la búsqueda ya hecha.
- «Ahora no» deja el Resumen de siempre y no vuelve a preguntar en ese navegador, igual
  que al ocultar los primeros pasos. Estos siguen ofreciendo crear la empresa.
- A quien entra por una invitación no se le pregunta: ya tiene empresa.

**La pantalla de confirmación** enseña todo lo que se va a guardar, de dónde sale, y
una casilla en cada cosa:

```
¿Es esta tu empresa?
EMPRESA EJEMPLO, S.L. · B00000000
Así se llamará tu equipo  [ Empresa Ejemplo, S.L. ]

Qué vendes                                     De tus contratos
[x] SAP · 14 contratos     [x] Ciberseguridad · 6 contratos
    Cada mañana, un correo con lo nuevo de esto.

Limitar lo que ves
[ ] Solo Madrid, Andalucía y Galicia
[ ] Solo desde 40.000 €

Qué acreditas
[x] ENS categoría Media, hasta el 17/12/2028   Registro del CCN
[x] 12 contratos como referencias              Últimos tres años

Tus datos
[x] Calle Ejemplo, 1, Madrid                   Registro del CCN
[x] Pyme                                       De tus contratos

[ Sí, es mi empresa ]   No es
```

Un apartado sin nada no sale, salvo «Qué vendes»: si no se sabe, se elige ahí mismo de
la lista de tecnologías, y se puede dejar vacío. Con ENS y sin contratos, la pantalla es
la misma con lo que haya. Sin una cosa ni la otra, se pide el nombre, como hoy, y
también qué vende.

**Después** se invita al equipo, como hoy, y se puede dejar para luego. El último paso
ofrece primero ver las licitaciones abiertas que encajan, en el Radar, y después
completar lo que falta: facturación y otros certificados, que ya se pueden soltar en
PDF. Sin tecnologías no se promete que nada encaje: lo primero es elegirlas.

## 5. Reglas

- **Solo las tecnologías llegan marcadas como filtro**, y todas las que tenga, sin tope.
  Las comunidades y el importe se ofrecen sin marcar. Los CPV dejan de guardarse.
- **Importar desde «Encuentra licitaciones para tu empresa»** sigue la misma regla: como
  no tiene casillas, deja de guardar CPV y también comunidades.
- El importe que se ofrece es el mínimo habitual que ya calcula Mi perfil.
- **Las alertas son las de hoy**, una diaria por tecnología hasta cinco, y la pantalla lo
  dice antes de confirmar. Se quitan en Mi Watchlist.
- **Pyme** sale del contrato más reciente que lo diga. Si ninguno lo dice, no se ofrece.
- **Nada se guarda sin que se haya visto** y sin confirmar.
- El ENS se guarda como certificación de la empresa con su caducidad, así que avisa
  antes de caducar y cuenta en «¿cumples lo que pide el pliego?». Con varios sistemas,
  una por categoría, con la caducidad más lejana. Lo caducado no se ofrece.
- El NIF no va en la dirección de la página ni en ningún evento de uso.
- Si guardar falla a medias, se dice y se reintenta sin crear la empresa otra vez, como
  hoy.

## 6. El registro del CCN

- Se lee una vez por semana y se guarda entero: NIF, nombre, domicilio, localidad, web,
  categoría, fecha de concesión y caducidad.
- **Solo empresas con NIF de persona jurídica.** Los autónomos y las entidades públicas
  no se guardan. Los que vienen sin NIF tampoco (26 de 2.789).
- Una lectura que falle, o que traiga menos de la mitad que la anterior, no borra lo
  guardado y avisa como las demás fuentes.
- Lo que sale de aquí lo dice y enlaza al registro.
- **Condiciones de uso.** Su `robots.txt` no existe (404), la página pide no salir en
  buscadores y su «Aviso Legal» no lleva a ningún sitio. No hay una prohibición ni un
  permiso escritos. Leerlo es decisión del propietario: aprobar este diseño es darla.

## 7. Entrega y medición

Tres cambios, en este orden y cada uno útil por sí solo:

1. **Que el alta no esconda licitaciones:** la regla de los filtros de §5. Es lo más
   pequeño y lo que más daño hace hoy.
2. **La pregunta en Resumen y la pantalla de confirmación**, con lo que ya sabemos.
3. **El registro del CCN:** tabla nueva, lectura semanal y sus filas en la pantalla.

Se cuenta cada alta terminada, sin persona ni NIF: si empezó en Resumen o en Equipo, y
si se reconoció por contratos, por el CCN, por nada, o si no dio el NIF. Cuando haya 20
con NIF, si más de una de cada cuatro salió sin reconocer, se vuelve a la fuente de pago.

Cada cambio actualiza sus casos de uso (CU-34, CU-51 y CU-53).

## 8. Lo que queda fuera

- **Las empresas que ya se dieron de alta** conservan sus filtros: cambiar sus datos en
  bloque es del propietario. Los pueden quitar en Equipo › Empresa.
- **Dos personas con el mismo NIF** crean dos empresas, como hoy. Avisar revelaría que
  esa empresa ya es cliente.
- **Deducir certificados de lo ganado** («tres contratos tuyos pedían ISO 27001»): solo
  saldría en el 2 % de las empresas.

## 9. A criterio de quien lo construya

El acabado visual, con la pantalla del alta actual como base; los nombres de tabla,
ruta y evento; el día de la lectura semanal; y si la propuesta se arma en una llamada
nueva o ampliando la de Mi perfil, siempre que la calcule el servidor.
