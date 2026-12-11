# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P11 (2026-12-11, aprobado por el mantenedor): si la clave gratuita de Gemini falla por lentitud o saturación (tiempo agotado, 500 o 503), durante
unos minutos lo rápido y las consultas cortas van directamente con la de pago, en vez de esperar a la gratuita (hasta 8 s) en cada petición.

- **Entra** cuando una llamada con la gratuita se da por fallida por tiempo agotado o saturación: un 503 que se arregla reintentando no cuenta. Solo si
  la de pago se puede usar (hay clave, no se ha llegado al tope de gasto del mes y tiene saldo): el tope y su comportamiento no cambian.
- **Dura** DURACION_BASE_SEG y se dobla con cada prueba que falla seguida (hasta DURACION_MAX_SEG); cada prueba que sale bien la acorta un escalón.
  Lo deciden los hechos de las últimas llamadas, no la hora.
- **Para volver**, una sola llamada de prueba con la gratuita (las demás siguen con la de pago mientras tanto). Si responde bien, se sale; si vuelve a
  fallar por lo mismo, otra vez el modo, más largo. Cualquier respuesta buena de la gratuita, también fuera de la prueba, saca del modo.
- **No cambia**: el 429 del cupo diario (A8b: se pasa a la de pago sin esperar, como siempre), lo «a fondo» y las fuentes (ya van primero con la de
  pago) ni las medidas, que no usan la clave de pago.
Se apunta en el registro cuándo entra, cuándo prueba y cuándo sale. Vive en memoria: al reiniciar Lina, se empieza por la gratuita."""
import threading
import time

DURACION_BASE_SEG = 180          # 3 min la primera vez
DURACION_MAX_SEG = 1800          # 30 min como mucho (3, 6, 12, 24, 30)
PRUEBA_CADUCA_SEG = 60           # una prueba que no deja ningún hecho (p. ej., el modelo gratuito estaba en pausa) no bloquea las siguientes
SALAS = ("rapido", "mini")       # lo que va primero con la gratuita

_cerrojo = threading.Lock()
_estado: dict = {"activo": False, "hasta": 0.0, "nivel": 0, "probando": None}


def _log(mensaje):
    from lina.nucleo import registro
    registro.log(mensaje)


def _duracion(nivel):
    return min(DURACION_BASE_SEG * 2 ** nivel, DURACION_MAX_SEG)


def _minutos(segundos):
    return f"{segundos / 60:.0f} min" if segundos >= 60 else f"{segundos:.0f} s"


def activo():
    return _estado["activo"]


def reiniciar():
    """Para las pruebas: como recién arrancado."""
    with _cerrojo:
        _estado.update(activo=False, hasta=0.0, nivel=0, probando=None)


def observar(nombre_clave, hecho, motivo="", ahora=None, pago_disponible=None):
    """Lo que acaba de pasar con una llamada. `hecho`: «ok» (respondió) o «lento» (se dio por fallida por tiempo agotado o saturación). Solo cuenta la
    gratuita. `motivo`, para el registro («503», «tiempo agotado»)."""
    if nombre_clave != "gratis" or hecho not in ("ok", "lento"):
        return
    ahora = time.monotonic() if ahora is None else ahora
    with _cerrojo:
        if hecho == "ok":
            if _estado["activo"]:
                _estado.update(activo=False, probando=None, nivel=max(0, _estado["nivel"] - 1))
                _log(f"Clave gratuita: ha respondido bien; vuelvo a usarla primero (si vuelve a ir lenta, la de pago irá delante "
                     f"{_minutos(_duracion(_estado['nivel']))})")
            return
        if pago_disponible is None:
            from lina.nucleo.opcionales import PRES
            pago_disponible = getattr(PRES, "pago_disponible", lambda: False)()
        if not pago_disponible:
            return
        if _estado["activo"] and _estado["probando"] is None and ahora < _estado["hasta"]:
            return                                    # ya estaba en el modo (una llamada que acabó en la gratuita tras fallar la de pago)
        if _estado["activo"]:                         # falló la prueba: más largo
            _estado["nivel"] += 1
        segundos = _duracion(_estado["nivel"])
        _log(f"Clave gratuita lenta o saturada ({motivo or 'sin respuesta'}): "
             + (f"la prueba ha fallado, sigo con la de pago delante {_minutos(segundos)}" if _estado["activo"]
                else f"uso la de pago delante {_minutos(segundos)} antes de volver a probarla"))
        _estado.update(activo=True, hasta=ahora + segundos, probando=None)


def ordenar(modo, gratis, pago, ahora=None):
    """Las claves en orden para `modo`, o None si el modo no aplica (y manda el orden de siempre). En el modo: la de pago delante; al acabar el tiempo,
    una sola llamada de prueba con la gratuita delante."""
    if modo not in SALAS or not gratis or not pago:
        return None
    ahora = time.monotonic() if ahora is None else ahora
    with _cerrojo:
        if not _estado["activo"]:
            return None
        if ahora < _estado["hasta"]:
            return [pago, gratis]
        probando = _estado["probando"]
        if probando is not None and ahora - probando < PRUEBA_CADUCA_SEG:
            return [pago, gratis]                     # ya hay una prueba en marcha: las demás, con la de pago
        _estado["probando"] = ahora
    _log("Clave gratuita: la pruebo otra vez con una sola llamada")
    return [gratis, pago]
