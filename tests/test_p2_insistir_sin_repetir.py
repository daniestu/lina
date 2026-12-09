# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P2 y P4 («Lina menos pesada», 2026-12-09): insistir sin repetir y aprender lo que funcionó. (1) Una orden sobre lo mismo que ya ha fallado dos veces en
la petición (la misma vía, aunque cambien las opciones) no se ejecuta: se pide otra estrategia; una búsqueda que no encuentra nada no cuenta como fallo.
(2) Lo bloqueado tal cual no se vuelve a juzgar. (3) La nota al insistir lleva lo intentado con su resultado y unas pautas generales, sin empujar a hacer
de más. (4) Tras insistir, si salió bien por los hechos, lo que funcionó se puede aprender como receta. Casos inventados; sin red ni IA."""
import sys
from unittest.mock import MagicMock

import pytest

from lina.nucleo import herramientas as H


@pytest.fixture
def ej(monkeypatch):
    monkeypatch.setattr(H, "anotar", lambda *a: None)
    e = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    e.ejecutadas, e.respuestas = [], {}

    def falsa(args):
        comando = args["comando"]
        e.ejecutadas.append(comando)
        return e.respuestas.get(comando, "código de salida: 0 (0 s)\n")
    monkeypatch.setattr(e, "_herramienta", falsa)
    return e


def _orden(ej, comando):
    return ej.herramienta({"comando": comando, "motivo": "x"})


def test_la_misma_via_que_ya_fallo_dos_veces_no_se_repite(ej):
    ej.respuestas = {"frobnicador registrar nuevo": "código de salida: 1 (0 s)\n\nError: acepta los términos primero",
                     "frobnicador --forzar registrar nuevo": "código de salida: 1 (0 s)\n\nError: acepta los términos primero"}
    _orden(ej, "frobnicador registrar nuevo")
    _orden(ej, "frobnicador --forzar registrar nuevo")                       # otra opción: la misma vía
    r = _orden(ej, "frobnicador --forzar --sí registrar   nuevo")
    assert r.startswith("NO EJECUTADO: es la misma vía (frobnicador sobre nuevo, registrar) que ya ha fallado 2 veces")
    assert "acepta los términos primero" in r and "mira el estado real o usa otra herramienta" in r
    assert len(ej.ejecutadas) == 2
    assert not str(_orden(ej, "frobnicador estado")).startswith("NO EJECUTADO")        # otra cosa del mismo programa: sí
    assert ej.ejecutadas[-1] == "frobnicador estado"


def test_un_exito_sobre_lo_mismo_vuelve_a_dejarla_y_cada_peticion_empieza_de_cero(ej):
    ej.respuestas = {"frobnicador registrar nuevo": "código de salida: 1 (0 s)\n\nfallo"}
    _orden(ej, "frobnicador registrar nuevo")
    ej.respuestas = {}
    _orden(ej, "frobnicador registrar nuevo --bien")                          # salió bien: la vía vuelve a estar limpia
    ej.respuestas = {"frobnicador registrar nuevo": "código de salida: 1 (0 s)\n\nfallo"}
    _orden(ej, "frobnicador registrar nuevo")
    assert not str(_orden(ej, "frobnicador registrar nuevo")).startswith("NO EJECUTADO")
    assert str(_orden(ej, "frobnicador registrar nuevo")).startswith("NO EJECUTADO")
    ej.nueva_tarea()
    assert not str(_orden(ej, "frobnicador registrar nuevo")).startswith("NO EJECUTADO")


def test_una_busqueda_que_no_encuentra_nada_no_cuenta_como_fallo(ej):
    ej.respuestas = {"grep -r zarandaja /tmp/x": "código de salida: 1 (0 s)\n\n(sin salida)"}
    for _ in range(4):
        assert not str(_orden(ej, "grep -r zarandaja /tmp/x")).startswith("NO EJECUTADO")


def test_lo_bloqueado_tal_cual_no_se_vuelve_a_juzgar(ej):
    ej.respuestas = {"frobnicador --borra-todo": "BLOQUEADO: eso no se hace."}
    assert _orden(ej, "frobnicador --borra-todo") == "BLOQUEADO: eso no se hace."
    assert _orden(ej, "frobnicador   --borra-todo") == "YA BLOQUEADO en esta petición (no se vuelve a mirar): BLOQUEADO: eso no se hace."
    assert ej.ejecutadas == ["frobnicador --borra-todo"]


# ---------------------------------------------------------------- la nota al insistir
@pytest.fixture
def asistente():
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    return a, A


def test_la_nota_lleva_lo_intentado_con_su_resultado(asistente):
    a, _ = asistente
    a.acciones_turno = [("mas_herramientas", {"grupo": "sistema"}, "Cargado"),
                        ("buscar_web", {"consulta": "frobnicador linux"}, "Búsqueda: 0 resultados"),
                        ("ejecutar_comando", {"comando": "pacman -Ss frobnicador"}, "código de salida: 1 (0 s)\n\n(sin salida)"),
                        ("ejecutar_comando", {"comando": "frobnicador --version"}, "código de salida: 0 (0 s)\n\n1.0")]
    assert a._intentos_de_la_peticion() == ["- buscar_web: frobnicador linux → Búsqueda: 0 resultados",
                                            "- ejecutar_comando: pacman -Ss frobnicador → falló (código 1): (sin salida)",
                                            "- ejecutar_comando: frobnicador --version → bien"]


def test_las_pautas_piden_otra_estrategia_y_no_empujan_a_hacer_de_mas(asistente):
    _, A = asistente
    p = A.PAUTAS_INSISTIR
    for debe in ("NO repitas lo que ya ha fallado", "mira el estado real", "Cambia de estrategia", "el gestor de paquetes y Flatpak tienen su propia búsqueda",
                 "la voz lo oyó mal", "dilo en una frase con el motivo"):
        assert debe in p
    for nunca in ("no pares", "MCP", "mcp_servidores", "instala lo que falte", "cuenta qué probaste"):
        assert nunca not in p


# ---------------------------------------------------------------- P4: lo que funcionó tras insistir se puede aprender
@pytest.mark.parametrize("insistio_bien, aprende", [(True, True), (False, False)])
def test_tras_insistir_se_aprende_solo_si_salio_bien_por_los_hechos(asistente, insistio_bien, aprende):
    a, _ = asistente
    a.ejecutor = MagicMock(receta_turno=False, duda="", contaminado="", pendientes=[])
    a._REC = lambda: MagicMock()
    a._recetas_de_pasos_activas = lambda: True
    a._cumplida_por_hechos = lambda: False
    a.turno_aceptado, a.insistiendo, a._insistio_bien = True, True, insistio_bien
    llega = []
    a._frase_para_receta = lambda: llega.append(1) or ""                      # hasta aquí llega solo si no se descarta antes
    a.pregunta_pura, a.historial = "", []
    a._aprender_pasos()
    assert bool(llega) is aprende
