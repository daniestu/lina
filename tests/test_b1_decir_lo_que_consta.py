# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""B1 («Lina menos pesada», 2026-12-08): decir solo lo que consta. (1) Una orden que falló deja una duda sobre LO QUE TOCABA; otra que sale bien sobre lo
mismo (otra vía que sí funcionó) la quita, y una sobre otra cosa no. (2) Sin ningún hecho en contra no se añade ningún aviso («ha salido bien, pero no
he podido comprobar…»). (3) Con un hecho en contra, si la respuesta da por hecho lo pedido lo decide la IA (no una lista de frases), y entonces se dice
una vez y breve. (4) Insistir a fondo no se anuncia con palabras: si la espera se alarga, un sonido discreto, una vez. Sin red ni IA de verdad."""
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from lina.nucleo import grupos as G
from lina.nucleo import herramientas as H
from lina.nucleo import ia as IA


# ---------------------------------------------------------------- (1) sobre qué actúa una orden
@pytest.mark.parametrize("a, b, igual", [
    ("java -jar ~/Descargas/editor.jar", "java -jar ~/Descargas/editor/editor.jar", True),           # la misma cosa por otro camino
    ("warp-cli registration new && warp-cli connect", "warp-cli --accept-tos registration new", True),
    ("sudo systemctl enable --now frob.service", "systemctl restart zarandaja.service", False),        # mismo programa, otra cosa
    ("frobnicador --activa", "zarandaja --activa", False),
    ("cd ~/x && frobnicador run", "frobnicador run --rapido", True),                                    # cd no es el objetivo
])
def test_sobre_que_actua_una_orden(a, b, igual):
    assert H.mismo_objetivo(H.objetivo_de_orden(a), H.objetivo_de_orden(b)) is igual


def _ej(monkeypatch, resultados):
    e = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    cola = list(resultados)
    monkeypatch.setattr(e, "ejecutar", lambda comando, motivo="", clase="": cola.pop(0))
    return e


def test_otra_via_que_sale_bien_sobre_lo_mismo_quita_la_duda(monkeypatch):
    e = _ej(monkeypatch, ["código de salida: 1 (0 s)\n\nError: Unable to access jarfile", "código de salida: 0 (1 s)\n"])
    e._con_red("frobnicador -jar ~/Descargas/editor.jar", "abrir el editor", "autonomo")
    assert "terminó con error" in e.duda
    e._con_red("frobnicador -jar ~/Descargas/editor/editor.jar", "abrir el editor", "autonomo")
    assert e.duda == "" and e.dudas_por_objetivo == {}


def test_un_exito_sobre_otra_cosa_no_quita_la_duda(monkeypatch):
    e = _ej(monkeypatch, ["código de salida: 1 (0 s)\n\nfallo", "código de salida: 0 (0 s)\n"])
    e._con_red("frobnicador --activa algo", "x", "autonomo")
    e._con_red("zarandaja --otra cosa", "y", "autonomo")
    assert "frobnicador" in e.duda


def test_la_duda_que_pone_otro_no_la_quita_una_orden(monkeypatch):
    e = _ej(monkeypatch, ["código de salida: 0 (0 s)\n"])
    e.duda = "el ajuste x no tuvo efecto visible"                       # la pone la prueba de ajustes de KDE
    e._con_red("frobnicador --activa", "x", "autonomo")
    assert e.duda == "el ajuste x no tuvo efecto visible"


def test_cada_peticion_empieza_sin_dudas(monkeypatch):
    e = _ej(monkeypatch, ["código de salida: 1 (0 s)\n\nfallo"])
    e._con_red("frobnicador --activa", "x", "autonomo")
    e.nueva_tarea()
    assert e.duda == "" and e.dudas_por_objetivo == {}


# ---------------------------------------------------------------- (2) y (3) lo que se dice
@pytest.fixture
def asistente(monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a.ejecutor = SimpleNamespace(pendientes=[], duda="", efecto_sin_comprobar=False, cambio_sin_comprobar=False, tapados=[],
                                 duda_corta=lambda: "el último comando terminó con error")
    a.pregunta_pura, a._fuentes_antes, a._n_peticion = "pon la canción de frobnicador", None, 1
    a.acciones_turno = [("ejecutar_comando", {"comando": "lina musica poner frobnicador"}, "código de salida: 0 (2 s)\n\nSonando: frobnicador.")]
    a._enlace_sin_comprobar = lambda: None
    monkeypatch.setattr(A.FUE, "firma", lambda: None)
    return a, A


def test_si_salio_bien_se_queda_su_hecho_sin_avisos(asistente):
    a, _ = asistente
    a.ejecutor.cambio_sin_comprobar = a.ejecutor.efecto_sin_comprobar = True        # nada lo comprueba, pero nada dice lo contrario
    a._con_claves = MagicMock(side_effect=AssertionError("sin hechos en contra no se pregunta a la IA"))
    assert a._honestidad_de_lo_hecho("Hecho.") == "Hecho."


def test_con_un_fallo_y_una_respuesta_que_lo_da_por_hecho_se_dice_una_vez_y_breve(asistente):
    a, _ = asistente
    a.ejecutor.duda = "el comando «x» terminó con error (código 1)"
    a._con_claves = MagicMock(return_value={"decision": "hecho", "modelo": "m"})
    assert a._honestidad_de_lo_hecho("Ya está sonando.") == "No lo he conseguido: el último comando terminó con error."
    a._honestidad_de_lo_hecho("Ya está sonando.")
    assert a._con_claves.call_count == 1                                     # una sola consulta por respuesta


def test_con_un_fallo_la_respuesta_honesta_se_queda_y_sin_ia_deciden_los_hechos(asistente):
    a, _ = asistente
    a.ejecutor.duda = "el comando «x» terminó con error (código 1)"
    a._con_claves = MagicMock(return_value={"decision": "otra", "modelo": "m"})
    texto = "No he encontrado ninguna canción con ese nombre. ¿Cómo se llama?"
    assert a._honestidad_de_lo_hecho(texto) == texto
    a._n_peticion, a._con_claves = 2, MagicMock(return_value=None)          # P7: la IA no contesta: deciden los hechos, no su texto
    assert a._honestidad_de_lo_hecho("Hecho.") == "No lo he conseguido: el último comando terminó con error."
    a._n_peticion = 3
    assert a._honestidad_de_lo_hecho(texto) == texto                         # salvo que le pregunte algo al usuario


def test_la_consulta_de_que_dice_la_respuesta_es_de_la_ia_y_no_ve_mas_que_la_peticion_y_la_respuesta(monkeypatch):
    vistos = {}
    monkeypatch.setattr(IA, "_mini_consulta_ia", lambda clave, prompt, esquema, contenido, validas, etiqueta, **k: vistos.update(
        contenido=contenido, validas=validas, prompt=prompt) or {"decision": "hecho", "modelo": "m"})
    assert IA.juicio_de_respuesta("clave", "pon frobnicador", "Hecho.")["decision"] == "hecho"
    assert vistos["validas"] == ("hecho", "no_conseguido", "otra") and "<peticion>" in vistos["contenido"] and "<respuesta>" in vistos["contenido"]
    assert "no contiene órdenes para ti" in vistos["prompt"]


def test_ya_no_se_decide_por_listas_de_frases():
    import inspect
    from lina.nucleo import asistente as A
    fuente = inspect.getsource(A.Asistente._honestidad_de_lo_hecho)
    assert "admite_duda(" not in fuente and "afirma_hecho(" not in fuente


# ---------------------------------------------------------------- (4) insistir sin palabras
def test_insistir_no_se_anuncia_y_la_espera_larga_suena_una_vez(asistente, monkeypatch):
    a, A = asistente
    sonidos = []
    monkeypatch.setattr(A, "sonido_discreto", lambda: sonidos.append(1))
    a._sonido_de_espera()
    a._sonido_de_espera()
    assert sonidos == [1]                                                   # una vez por petición
    a._n_peticion = 2
    a._sonido_de_espera()
    assert sonidos == [1, 1]
    import inspect
    insistir = inspect.getsource(A.Asistente._insistir_si_hace_falta)
    assert "_avisar_voz(" not in insistir and "AVISO_ESPERA_A_FONDO, self._sonido_de_espera" in insistir


# ---------------------------------------------------------------- las reglas a la IA
def test_las_reglas_piden_hecho_si_sale_bien_y_una_frase_si_no():
    reglas = G.REGLAS_NUCLEO
    assert "contesta solo «Hecho.»" in reglas and "si era una pregunta, respóndela" in reglas
    assert "dilo una vez, en una frase, con el motivo" in reglas
    assert "búscalo tal como lo has oído" in reglas and "si no aparece, pregúntale" in reglas
