# Motivo de retirada en un clic, y que cuente en el score

Aprobado por el propietario el 2026-12-30.

## Para qué

De nueve oportunidades «Caliente» retiradas o en curso, siete se retiraron, y las
retiradas dicen «no presentada», «otro» o nada. Sin la causa no se sabe si falló el
Radar o el equipo, y la propuesta de pesos cuenta una retirada por «no encaja» como
una oportunidad abierta, es decir, como un acierto.

## Qué cambia

- **Las cuatro vías de retirar piden la causa** con los mismos botones: el diálogo de
  cierre (tablero y ficha), el NO-GO, «No nos presentamos» de la Agenda y «Marcar como
  retirada» del aviso de adjudicación. Ninguna viene marcada y una es obligatoria.
  Quien no la sabe tiene «Se nos pasó» y «Otro». La nota es opcional, salvo en un NO-GO
  por «Otro»: ahí hace de motivo de la decisión, que la API exige.
- **Varias a la vez** llevan una sola causa.
- **Cuentan como fallo del Radar** «no encaja», «sin rentabilidad» y «rival
  instalado», que son lo que intentan medir la afinidad, el margen y la competencia.
  Pasan del lado de las abiertas al de las descartadas en la propuesta por triaje. Las
  demás siguen como abiertas: «sin capacidad» no dice que la licitación fuera mala.
- **Mi perfil** dice cuántas de las descartadas son retiradas. La propuesta sigue sin
  aplicarse sola.

## Qué no cambia

- La API no pasa a exigir la causa: rompería a los clientes del contrato público.
- Los códigos guardados son los de siempre; las retiradas antiguas no se reescriben.
- Los informes siguen llamando «No presentada» a ese código.

## Caminos considerados

1. **Solo los pesos (elegido).** Previsible y con visto bueno de la persona. Es lento
   (diez abiertas y diez descartadas) y no baja un tipo de contrato concreto.
2. **Bajar además las licitaciones parecidas.** Se nota desde la primera retirada, pero
   una o dos esconderían licitaciones buenas.
