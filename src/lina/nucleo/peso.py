# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""B0: lo pesada que ha sido cada petición, solo con números, para comparar antes y después (bloque «Lina menos pesada», 2026-12-08). Por petición:
cuántas acciones pidió la IA, cuántas acabaron con error de verdad (una búsqueda que no encuentra nada no lo es), cuántas no se ejecutaron (bloqueadas,
nada que borrar, ya instalado…), cuántas repitió igual, si insistió a fondo, cuántos avisos se dijeron a mitad, cuántos caracteres se dijeron al final,
cómo acabó según los hechos y una huella de la frase (HMAC con una clave local, no reversible) para contar las peticiones que repites. Nada de texto."""
import hashlib
import hmac
import json
import os
import re
import secrets
import unicodedata

from lina.nucleo import ejecucion as EJ
from lina.nucleo import rutas as RUT

ARCHIVO_CLAVE = RUT.ESTADO / "huella.clave"
# Cómo acabó una petición, por los hechos (no por cómo lo diga la IA)
FINES = ("respuesta", "hecho", "comprobado", "no_consta", "duda", "pendiente", "directa")
# Lo que el código no llega a ejecutar: empieza así el resultado que recibe la IA
_NO_EJECUTADA = ("BLOQUEADO", "TOPE ALCANZADO", "NO EJECUTADO", "NO SE HA EJECUTADO", "NO ABIERTO", "YA INSTALADO", "No existe nada que coincida")
_SOLO_INFORMAN = {"buscar_web", "leer_web", "buscar_youtube", "mirar_pantalla", "ver_pantalla", "mas_herramientas", "pensar_a_fondo", "usar_fuente",
                  "necesito_datos_actuales", "mirar_contexto", "ver_diario", "ver_recetas", "ver_juegos", "ver_gasto", "mis_ajustes", "ver_papelera"}


def _sin_salida(resultado):
    """¿El resultado de una orden no trae nada más que su código de salida?"""
    lineas = [l for l in str(resultado).splitlines()[1:] if l.strip() and not l.startswith("[")]
    return not lineas or all(l.strip() == "(sin salida)" for l in lineas)


def resumen_de_acciones(acciones, es_lectura):
    """{acciones, errores, bloqueadas, repetidas} de las acciones de una petición [(herramienta, datos, resultado)]. Un error de verdad: una orden con
    código distinto de 0, salvo la de solo mirar que termina con 1 sin salida (no ha encontrado nada: no es un error)."""
    vistas, n, errores, bloqueadas, repetidas = set(), 0, 0, 0, 0
    for nombre, args, resultado in acciones or []:
        if nombre in ("mas_herramientas", "pensar_a_fondo"):
            continue
        n += 1
        clave = (nombre, json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str))
        repetidas += clave in vistas
        vistas.add(clave)
        r = str(resultado)
        if r.startswith(_NO_EJECUTADA):
            bloqueadas += 1
            continue
        rc = EJ._codigo_de_salida(r)
        if rc not in (0, None):
            comando = str((args or {}).get("comando", ""))
            if not (rc == 1 and es_lectura(comando) and _sin_salida(r)):
                errores += 1
        elif r.startswith(("La herramienta ha fallado", "Error")):
            errores += 1
    return {"acciones": n, "errores": errores, "bloqueadas": bloqueadas, "repetidas": repetidas}


def fin_de_peticion(acciones, pendientes=False, sustituida=False, comprobado=False, duda=False):
    """Cómo acabó, por los hechos: pendiente de tu «sí», sustituida por lo que consta, con duda, comprobada, hecha (cambió algo) o solo respuesta."""
    if pendientes:
        return "pendiente"
    if sustituida:
        return "no_consta"
    if duda:
        return "duda"
    if comprobado:
        return "comprobado"
    if any(nombre not in _SOLO_INFORMAN for nombre, _, _ in acciones or []):
        return "hecho"
    return "respuesta"


def _clave(archivo=None):
    """La clave local de la huella (se crea una vez, solo la puede leer tu usuario). None si no se puede."""
    archivo = archivo or ARCHIVO_CLAVE
    try:
        return bytes.fromhex(archivo.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pass
    try:
        RUT.asegurar(archivo.parent)
        nueva = secrets.token_hex(32)
        fd = os.open(archivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(nueva)
        return bytes.fromhex(nueva)
    except (OSError, ValueError):
        try:
            return bytes.fromhex(archivo.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None


def huella(texto, archivo=None):
    """16 cifras hexadecimales de la frase (sin mayúsculas, tildes ni signos), con la clave local: la misma frase da la misma huella, y de la huella no se
    puede sacar la frase. "" si no hay frase o no hay clave."""
    plano = "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if unicodedata.category(c) != "Mn")
    plano = " ".join(re.sub(r"[^\w\s]", " ", plano).split())
    clave = _clave(archivo) if plano else None
    if not clave:
        return ""
    return hmac.new(clave, plano.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def registro(resumen, fin, escalo=False, avisos=0, dichos=0, huella_frase=""):
    """Los campos que van a la línea de tiempos de la petición: solo números, el fin (de FINES) y la huella."""
    reg: dict[str, int | str] = {k: int(resumen.get(k, 0)) for k in ("acciones", "errores", "bloqueadas", "repetidas")}
    reg.update(escalo=int(bool(escalo)), avisos=int(avisos), dichos=int(dichos), fin=fin if fin in FINES else "respuesta")
    if re.fullmatch(r"[0-9a-f]{16}", str(huella_frase or "")):
        reg["huella"] = huella_frase
    return reg
