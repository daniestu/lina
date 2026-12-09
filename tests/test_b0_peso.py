# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""B0 («Lina menos pesada», 2026-12-08): lo pesada que ha sido cada petición, solo con números, en tiempos.jsonl, y  lina tiempos peso  para comparar
antes y después. Una búsqueda que no encuentra nada no es un error; lo que el código no ejecuta (bloqueado, ya instalado…) va aparte; la huella de la
frase no deja saber cuál era. Con archivos en tmp_path: sin IA ni red."""
import json
import os
import stat

import pytest

from lina.nucleo import olvidar as OLV
from lina.nucleo import peso as PESO
from lina.nucleo import tiempos as TIE

AHORA = 1_800_000_000.0


def _lectura(comando):
    return comando.split()[0] in ("grep", "ls", "which", "pgrep")


# ---------------------------------------------------------------- lo que cuenta de las acciones
def test_cuenta_errores_de_verdad_y_no_las_busquedas_sin_resultados():
    acciones = [
        ("ejecutar_comando", {"comando": "grep -r frobnicador ~/.config"}, "código de salida: 1 (0 s)\n\n(sin salida)"),   # no ha encontrado nada
        ("ejecutar_comando", {"comando": "frobnicador --activa"}, "código de salida: 1 (0 s)\n\nerror: no existe"),        # esto sí
        ("ejecutar_comando", {"comando": "ls ~/no-existe"}, "código de salida: 2 (0 s)\n\nls: no existe"),                # 2 en una lectura sí cuenta
        ("ejecutar_comando", {"comando": "rm -rf /"}, "BLOQUEADO: no"),
        ("ejecutar_comando", {"comando": "flatpak install x.y.Z"}, "YA INSTALADO: No se ha ejecutado"),
        ("ejecutar_comando", {"comando": "frobnicador --activa"}, "código de salida: 1 (0 s)\n\nerror: no existe"),        # repetida igual
        ("mas_herramientas", {"grupo": "sistema"}, "Cargado"),                                                             # meta: no cuenta
    ]
    assert PESO.resumen_de_acciones(acciones, _lectura) == {"acciones": 6, "errores": 3, "bloqueadas": 2, "repetidas": 1}


@pytest.mark.parametrize("datos, fin", [
    ({"pendientes": True}, "pendiente"), ({"sustituida": True}, "no_consta"), ({"duda": True}, "duda"), ({"comprobado": True}, "comprobado"),
    ({}, "hecho"),
])
def test_como_acabo_por_los_hechos(datos, fin):
    assert PESO.fin_de_peticion([("ejecutar_comando", {}, "código de salida: 0")], **datos) == fin
    assert PESO.fin_de_peticion([("buscar_web", {}, "x")]) == "respuesta" and PESO.fin_de_peticion([]) == "respuesta"


# ---------------------------------------------------------------- la huella de la frase
def test_la_huella_es_la_misma_para_la_misma_frase_y_no_lleva_texto(tmp_path):
    clave = tmp_path / "huella.clave"
    h = PESO.huella("¿Pon la música de Frobnicador?", clave)
    assert len(h) == 16 and int(h, 16) >= 0
    assert PESO.huella("pon la musica de frobnicador", clave) == h                   # sin tildes, mayúsculas ni signos
    assert PESO.huella("pon la música de zarandaja", clave) != h
    assert stat.S_IMODE(os.stat(clave).st_mode) == 0o600 and "frobnicador" not in clave.read_text()
    assert PESO.huella("", clave) == ""
    otra = tmp_path / "otra.clave"
    assert PESO.huella("pon la música de frobnicador", otra) != h                     # otra clave, otra huella: no se puede adivinar con un diccionario


def test_olvidar_tiempos_borra_tambien_la_clave_de_la_huella():
    assert any(str(r).endswith("huella.clave") for r in OLV.QUE["tiempos"][1]())


# ---------------------------------------------------------------- en la línea de tiempos: solo eso
def test_el_registro_lleva_solo_los_numeros_el_fin_y_la_huella():
    c = TIE.Cronometro(lambda: 0.0)
    c.peso = PESO.registro({"acciones": 3, "errores": 1, "bloqueadas": 0, "repetidas": 0}, "hecho", escalo=True, avisos=0, dichos=6,
                           huella_frase="0123456789abcdef")
    reg = c.registro("g", "rapido", "atajo")
    assert {k: reg[k] for k in TIE.CAMPOS_PESO} == {"acciones": 3, "errores": 1, "bloqueadas": 0, "repetidas": 0, "escalo": 1, "avisos": 0,
                                                     "dichos": 6, "fin": "hecho", "huella": "0123456789abcdef"}
    assert PESO.registro({}, "inventado", huella_frase="texto de verdad")["fin"] == "respuesta"
    assert "huella" not in PESO.registro({}, "hecho", huella_frase="texto de verdad")
    assert "fin" not in TIE.Cronometro(lambda: 0.0).registro("g", "rapido")          # sin peso, el registro de siempre


def test_el_asistente_lo_apunta_en_cada_peticion_y_en_modo_privado_sin_huella():
    import inspect
    import sys
    from unittest.mock import MagicMock
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    atender = inspect.getsource(A.Asistente._atender)
    assert "crono.peso = self._peso_de_la_peticion(respuesta)" in atender
    a = A.Asistente.__new__(A.Asistente)
    a.modo_privado = True
    assert a._huella("pon frobnicador") == ""


# ---------------------------------------------------------------- lina tiempos peso
def _reg(seg_atras, fin, huella="", **numeros):
    base = {"acciones": 0, "errores": 0, "bloqueadas": 0, "repetidas": 0, "escalo": 0, "avisos": 0, "dichos": 6}
    base.update(numeros)
    r = {"t": int(AHORA - seg_atras), "ruta": "g", "modo": "rapido", "herramientas": 0, "fases": {"ia": 1.0}, "hasta_oirte": 1.0, "via": "atajo", "fin": fin, **base}
    if huella:
        r["huella"] = huella
    return r


def test_lina_tiempos_peso(tmp_path):
    regs = [_reg(4000, "hecho", "a" * 16, acciones=3, errores=1), _reg(3900, "hecho", "a" * 16, acciones=2),     # repetida a los 100 s
            _reg(2000, "no_consta", "b" * 16, acciones=8, errores=3, bloqueadas=2, escalo=1, avisos=1, dichos=60),
            _reg(100, "directa", "c" * 16, acciones=1),
            {"t": int(AHORA - 50), "ruta": "g", "modo": "rapido", "herramientas": 0, "fases": {}, "hasta_oirte": 1.0}]       # de antes de B0: no cuenta
    archivo = tmp_path / "tiempos.jsonl"
    archivo.write_text("".join(json.dumps(r) + "\n" for r in regs), encoding="utf-8")
    salida = []
    assert TIE.principal(["peso"], salida.append, archivo, ahora=AHORA) == 0
    texto = "\n".join(salida)
    assert "4 peticiones (3 con la IA)" in texto and "acciones por petición: mediana 3 · p90 3" in texto
    assert "con algún error de verdad: 2 (67 %) · errores 4 · no ejecutadas 2 · repetidas igual 0" in texto
    assert "insistió a fondo: 1 (33 %) · avisos dichos a mitad: 1" in texto
    assert "hecho 2" in texto and "sustituida por lo que consta 1" in texto and "directas 1" in texto
    assert "peticiones repetidas (la misma frase en menos de 5 min): 1" in texto
    for linea in salida[:-1]:
        assert len(linea) <= 100, linea
    vacio = []
    assert TIE.principal(["peso"], vacio.append, tmp_path / "no-hay.jsonl", ahora=AHORA) == 0 and "Todavía no hay" in vacio[0]
    assert TIE.principal(["peso", "x"], vacio.append, archivo) == 2
