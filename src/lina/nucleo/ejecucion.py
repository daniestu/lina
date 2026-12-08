# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Ejecución sencilla de órdenes (sin shell) y utilidades de rutas; lo comparten la red de seguridad y las herramientas."""
import os
import re
import subprocess

from lina.nucleo.clasificador import _HOME, _normalizar_ruta


def _abs(ruta):
    """Ruta absoluta y limpia (~, $HOME, relativas a tu carpeta personal, '..')."""
    ruta = _normalizar_ruta(str(ruta))
    if not ruta.startswith("/"):
        ruta = _HOME + "/" + ruta
    return os.path.normpath(ruta)


def _privilegios():
    return [] if os.geteuid() == 0 else ["sudo", "-n"]


def _ejecutar_simple(argv, timeout=15, entrada=None):
    """Un comando de comprobación o de deshacer, sin shell. Devuelve (código, salida) o (None, motivo) si no se pudo ejecutar."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, input=entrada, errors="replace",
                           env=dict(os.environ, LC_ALL="C.UTF-8", TERM="dumb"))
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)


def _como_root(argv, **k):
    return _ejecutar_simple([*_privilegios(), *argv], **k)


def _codigo_de_salida(resultado):
    m = re.match(r"código de salida: (-?\d+)", str(resultado))
    return int(m.group(1)) if m else None


SALIDA_DE_ORDEN = "código de salida: "        # así empieza el resultado de una orden (herramientas.Ejecutor._resultado)


def es_salida_de_orden(resultado):
    """¿Es el resultado de haber ejecutado una orden (con su código de salida)?"""
    return str(resultado).startswith(SALIDA_DE_ORDEN)


def salio_bien(resultado):
    """¿La orden acabó bien (código 0)? M4, primer paso: un solo sitio donde se mira, en vez de comparar el prefijo del texto en cada módulo. Cuando los
    resultados lleven su estructura (rc, salida, comprobado…), solo cambia esto."""
    return str(resultado).startswith(SALIDA_DE_ORDEN + "0")


class Resultado(str):
    """M4: lo que devuelve una herramienta. El texto es exactamente el que recibe la IA (es un str, y se envía tal cual); los hechos van aparte:
    `preparado` (quedó pendiente de tu «sí» y no se ha hecho nada) y `comprobado` (una herramienta de sistema miró el estado real después del
    cambio). Quien decide algo mira esto, nunca el texto: un resultado que solo DIGA «PREPARADO» o «COMPROBADO AHORA» (el de un servidor MCP, una
    web leída, la salida de una orden) no cuenta como tal. Sumarle texto con + da un str sin los hechos: para eso está con_texto()."""
    preparado = False
    comprobado = False

    def __new__(cls, texto, *, preparado=False, comprobado=False):
        r = super().__new__(cls, texto)
        r.preparado, r.comprobado = bool(preparado), bool(comprobado)
        return r


def con_texto(original, texto):
    """El mismo resultado con otro texto (al tapar claves o añadirle una nota): conserva sus hechos. Si el original no los tenía, el texto tal cual."""
    if isinstance(original, Resultado):
        return Resultado(texto, preparado=original.preparado, comprobado=original.comprobado)
    return texto


def esta_preparado(resultado):
    """¿Quedó pendiente de tu «sí» (y no se ha hecho nada)? Lo dice quien lo preparó (Ejecutor.preparar_accion y _dejar_pendiente), no el texto."""
    return isinstance(resultado, Resultado) and resultado.preparado


def esta_comprobado(resultado):
    """¿Una herramienta de sistema comprobó el estado real después del cambio (Ejecutor.sistema)? Lo dice ella, no el texto."""
    return isinstance(resultado, Resultado) and resultado.comprobado
