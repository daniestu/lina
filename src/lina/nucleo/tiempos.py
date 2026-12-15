# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Dónde se va el tiempo de cada petición (fase 11). Un cronómetro por fases, una línea en el registro y un archivo `tiempos.jsonl` que guarda SOLO números
(nunca lo que dijiste ni lo que contesté). `lina tiempos` lo resume.

Aparte, `escuchas.jsonl` (V3c): cómo terminó cada escucha del atajo (por silencio, por tu pulsación, «No te he oído» o el tope) con el día, sin hora, y
tiempos. Tampoco lleva audio ni texto. `lina tiempos escucha [días]` lo resume.

Y `llamadas_ia.jsonl` (V4a): por cada llamada a la IA, los tokens (de entrada, servidos desde la caché, de salida y de razonamiento), cuánto tardó, el
tamaño del principio fijo (instrucciones y herramientas) y una huella de 8 caracteres de ese principio, para saber si se repite sin guardar su contenido.
Solo el día, sin hora. `lina tiempos ia [días]` dice si la caché de Gemini se aprovecha y cuánto pesa el tamaño, con el criterio de la fila V4."""
import datetime
import json
import re
import statistics
import time
from contextlib import contextmanager
from typing import Any

from lina.nucleo import rutas as RUT
from lina.nucleo.idioma import N_, T

ARCHIVO = RUT.ESTADO / "tiempos.jsonl"
MAX_BYTES = 200_000          # al pasarse, se queda con las últimas MAX_LINEAS_TRAS_ROTAR líneas
MAX_LINEAS_TRAS_ROTAR = 500
FASES = ("whisper", "previas", "ia", "herramientas", "sintesis", "voz")
NOMBRES = {"whisper": N_("Whisper (voz a texto)"), "previas": N_("decisiones previas del código"), "ia": N_("IA"),
           "herramientas": N_("herramientas"), "sintesis": N_("síntesis de la voz"), "voz": N_("reproducción")}
HASTA_OIRTE = ("whisper", "previas", "ia", "herramientas", "sintesis")      # lo que pasa desde que terminas de hablar hasta que suena la primera palabra
# V13: cómo llegó la petición. Los registros de antes de V13 no lo llevan: con Whisper eran por voz (atajo o manos libres, sin distinguir); sin él pueden
# ser `lina di` o una pasada de `lina probar-ia` (que entonces también se guardaba aquí), y no cuentan.
VIAS = {"atajo": N_("Con el atajo"), "manos_libres": N_("Por manos libres"), "texto": N_("Con «lina di» (texto)"),
        "voz": N_("Por voz (registros antiguos: atajo y manos libres juntos)")}
MODOS = {"directa": N_("directas"), "rapido": N_("rápido"), "profundo": N_("a fondo")}
DIAS_TIEMPOS = 14
LENTA_SEG = 10.0                     # cuántas pasan de esto: la media sola engaña cuando unas pocas tardan muchísimo
ANCHO_ETIQUETA = 30

ARCHIVO_ESCUCHAS = RUT.ESTADO / "escuchas.jsonl"
MAX_LINEAS_ESCUCHAS = 5000           # ~450 KB: meses de uso
FINES = ("silencio", "pulsacion", "nada", "tope", "pulsacion_ignorada", "oye_lina", "bajada_en_falso")
# lo ÚNICO que se guarda de una escucha; «oye_lina» (V14a) es una activación por manos libres con algo sonando: su forma y números; «bajada_en_falso»
# (V6) es una vez que el manos libres bajó el sonido al oír una voz que no era para Lina: la hora (solo hora y minuto), cuánto duró y la pausa que puso
CAMPOS_ESCUCHA = ("dia", "fin", "ajuste", "silencio", "dur", "espera", "tras_corte", "forma", "bajado_ms", "voz_antes", "hora", "bajada_ms", "pausa")
CAMPOS_FALSA = ("hora", "bajada_ms", "pausa")      # solo de una bajada en falso
FORMAS_OYE = ("una_frase", "dos_tiempos", "sin_orden")
TRAS_CORTE_MAX = 10.0                # volver a pulsar antes de esto tras un corte por silencio cuenta como «posible corte a destiempo»
DIAS_ESCUCHA = 14

ARCHIVO_LLAMADAS = RUT.ESTADO / "llamadas_ia.jsonl"
MAX_LINEAS_LLAMADAS = 5000
CAMPOS_LLAMADA = ("dia", "modelo", "res", "seg", "ent", "cache", "sal", "raz", "pref", "conv", "huella", "repite", "pago", "motivo", "tras")
# Por qué se llamó a la IA, de esta lista y nada más: separa los reintentos de las llamadas normales al mirar la caché y el coste.
MOTIVOS = ("normal", "a_fondo", "hechos", "reintento", "pantalla", "comprobacion", "consulta", "resumen", "fuente", "medida", "otro")
REPITE_SEG = 300                     # el mismo principio en menos de esto: la caché debería aprovecharlo
DIAS_IA = 30
MOTIVO_APARTE = "medida"             # no es uso real: se enseña aparte y no cuenta para el criterio de V4
MIN_LLAMADAS_CACHE = 50              # criterio de V4 (escrito antes de medir)
MIN_LLAMADAS_TAMANO = 100
UMBRAL_CACHE = 0.30
# Cada comprobación de R3 (A11), que puede ser una o dos llamadas. La regla mira solo el uso real: tus pruebas con `lina fuentes probar` van aparte
ARCHIVO_COMPROBACIONES = RUT.ESTADO / "comprobaciones_fuente.jsonl"
MAX_LINEAS_COMPROBACIONES = 5000
CAMPOS_COMPROBACION = ("dia", "origen", "res", "intentos", "seg", "pago")
PRIMERAS_COMPROBACIONES = 100
MAX_SIN_VEREDICTO = 8
# La regla cuenta desde aquí: antes, una pasada del banco que disparase una fuente se apuntaba como uso real, y llamadas_ia.jsonl, que lo
# desmentiría, ya no llega tan atrás. Desde este día cada comprobación real cuadra con su llamada fuera de las medidas (auditoría del 2026-11-18).
INICIO_REGLA_FUENTES = "2026-11-13"
# V5a: la puerta de V5, escrita antes de medir (fila V5 del plan): en «a fondo», la mediana de lo que se ganaría hablando por frases (el tiempo de la
# última llamada, la que escribe la respuesta, menos el de una corta) tiene que ser de al menos 1 s. «Corta»: menos de 80 tokens de salida.
CAMPOS_PESO = ("acciones", "errores", "bloqueadas", "repetidas", "escalo", "avisos", "dichos", "fin", "huella")      # B0: lo único que se añade
V5_CORTA_TOKENS = 80
V5_PUERTA_SEG = 1.0
V5_DIAS_MEDIDA = 7
UMBRAL_PRINCIPIO_TOKENS = 6000
UMBRAL_DIFERENCIA_SEG = 0.5
UMBRAL_PARTE_ENTRADA = 0.70


class Cronometro:
    """Suma segundos por fase. El reloj se puede sustituir (pruebas)."""

    def __init__(self, reloj=time.monotonic):
        self.reloj = reloj
        self.fases = {}
        self.herramientas = 0
        self.llamadas = []                      # [(segundos, resultado)] de cada llamada a la IA de esta petición
        self.ultima = None                      # V5a: (segundos, tokens de salida) de la llamada que trajo el texto de la respuesta
        self.peso = None                        # B0: lo pesada que ha sido (peso.registro): acciones, errores, bloqueadas, repetidas, escalo, avisos, dichos, fin, huella
        self.inicio = reloj()

    def sumar(self, fase, segundos):
        self.fases[fase] = self.fases.get(fase, 0.0) + max(0.0, float(segundos))

    @contextmanager
    def medir(self, fase):
        t0 = self.reloj()
        try:
            yield
        finally:
            self.sumar(fase, self.reloj() - t0)

    def total(self):
        return self.reloj() - self.inicio

    def hasta_oirte(self):
        return sum(self.fases.get(f, 0.0) for f in HASTA_OIRTE)

    def registro(self, ruta, modo="", via=None):
        """La línea que se guarda: solo números, la ruta que se siguió y cómo llegó la petición (`via`, de VIAS). Sin texto del usuario."""
        reg = {"t": int(time.time()), "ruta": str(ruta)[:60], "modo": str(modo)[:12], "herramientas": self.herramientas,
               "fases": {k: round(v, 3) for k, v in self.fases.items()}, "hasta_oirte": round(self.hasta_oirte(), 3)}
        if via in VIAS and via != "voz":
            reg["via"] = via
        if self.llamadas:
            reg["llamadas"] = [[round(float(s), 3), str(r)[:12]] for s, r in self.llamadas[:30]]
        ultima = numeros_de_ultima(self.ultima)
        if ultima:
            reg["ultima"] = ultima
        if isinstance(self.peso, dict):
            reg.update({k: v for k, v in self.peso.items() if k in CAMPOS_PESO})
        return reg


def numeros_de_ultima(ultima):
    """V5a: [segundos, tokens de salida, a fondo (1/0)] de la llamada que escribió la respuesta, solo si son números (los tokens pueden faltar: None).
    Los registros de antes del 2026-12-08 tienen solo los dos primeros (sin el modo de la llamada): se devuelven así y la puerta no los cuenta."""
    try:
        seg, sal, *resto = ultima
    except (TypeError, ValueError):
        return None
    if len(resto) > 1 or not isinstance(seg, (int, float)) or isinstance(seg, bool) or seg < 0:
        return None
    sal = int(sal) if isinstance(sal, (int, float)) and not isinstance(sal, bool) and sal >= 0 else None
    if not resto:
        return [round(float(seg), 3), sal]
    if resto[0] not in (0, 1) or not isinstance(resto[0], (int, bool)):
        return None
    return [round(float(seg), 3), sal, int(resto[0])]


def _s(x):
    return f"{x:.1f}".replace(".", ",") + " s"


def linea_de_registro(reg):
    """La línea legible para el registro del sistema."""
    f = reg["fases"]
    partes = [f"{k} {_s(f[k])}" for k in FASES if k in f]
    if reg["herramientas"]:
        partes.append(f"{reg['herramientas']} herramientas")
    if reg.get("llamadas"):
        partes.append(f"{len(reg['llamadas'])} llamadas a la IA ({', '.join(f'{_s(s)} {r}' for s, r in reg['llamadas'][:8])})")
    return "Tiempos [" + reg["ruta"] + "]: " + " · ".join(partes) + f" · hasta oírte {_s(reg['hasta_oirte'])}"


def guardar(reg, archivo=None):
    """Añade una línea al archivo, y lo recorta si crece. Nunca falla: medir es un extra."""
    archivo = archivo or ARCHIVO
    try:
        RUT.asegurar(archivo.parent)
        with open(archivo, "a", encoding="utf-8") as f:
            f.write(json.dumps(reg, ensure_ascii=False) + "\n")
        if archivo.stat().st_size > MAX_BYTES:
            lineas = archivo.read_text(encoding="utf-8").splitlines()[-MAX_LINEAS_TRAS_ROTAR:]
            archivo.write_text("\n".join(lineas) + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


def leer(archivo=None, ultimas=None, dias=None, ahora=None):
    """Los registros del archivo: los de los últimos `dias` días, o las últimas `ultimas` líneas, o todos."""
    archivo = archivo or ARCHIVO
    try:
        lineas = archivo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    desde = (ahora or time.time()) - dias * 86400 if dias else None
    out = []
    for linea in (lineas[-ultimas:] if ultimas else lineas):
        try:
            d = json.loads(linea)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("fases"), dict) and (desde is None or float(d.get("t") or 0) >= desde):
            out.append(d)
    return out


def via_de(reg):
    """Cómo llegó la petición, o None si es un registro antiguo que no se puede saber (sin `via` y sin Whisper)."""
    if reg.get("via") in VIAS:
        return reg["via"]
    return "voz" if "whisper" in reg.get("fases", {}) else None


def resumir(registros):
    """Media y mediana de cada fase y de «hasta oírte», y cuál es la fase más lenta (por la media)."""
    out: dict[str, Any] = {"n": len(registros), "fases": {}}
    for fase in FASES:
        valores = [r["fases"][fase] for r in registros if fase in r["fases"]]
        if valores:
            out["fases"][fase] = (statistics.mean(valores), statistics.median(valores), len(valores))
    totales = [r.get("hasta_oirte", 0.0) for r in registros]
    out["hasta_oirte"] = (statistics.mean(totales), statistics.median(totales)) if totales else None
    lentas = {f: v[0] for f, v in out["fases"].items() if f in HASTA_OIRTE}
    out["mas_lenta"] = max(lentas, key=lambda f: lentas[f]) if lentas else None
    return out


def resumir_llamadas(registros):
    """Las llamadas a la IA de esos registros: cuántas, tiempo medio y mediano, la más lenta y cuántas fallaron (y por qué). None si no hay ninguna."""
    todas = [(float(s), str(r)) for reg in registros for s, r in reg.get("llamadas", []) if isinstance(s, (int, float))]
    if not todas:
        return None
    duraciones = [s for s, _ in todas]
    fallidas: dict = {}
    for _, r in todas:
        if r != "ok":
            fallidas[r] = fallidas.get(r, 0) + 1
    return {"n": len(todas), "peticiones": sum(1 for reg in registros if reg.get("llamadas")), "media": statistics.mean(duraciones),
            "mediana": statistics.median(duraciones), "maxima": max(duraciones), "fallidas": fallidas}


def _mediana_y_lentas(valores):
    return statistics.median(valores), sum(1 for v in valores if v > LENTA_SEG)


def _linea_fase(etiqueta, valores, salida):
    mediana, lentas = _mediana_y_lentas(valores)
    extra = " · " + T("{n} de {total} pasan de 10 s", n=lentas, total=len(valores)) if lentas else ""
    salida(f"  {etiqueta:{ANCHO_ETIQUETA}} " + T("mediana {mediana}", mediana=_s(mediana)) + extra)


def _bloque(via, registros, salida):
    """Una forma de llegar (atajo, manos libres, texto): cuántas por modo, la mediana de cada fase y cuántas pasan de 10 s, y lo que más hace esperar."""
    if not registros:
        return
    modos = " · ".join(f"{T(MODOS[m])} {sum(1 for r in registros if r.get('modo') == m)}" for m in MODOS if any(r.get("modo") == m for r in registros))
    salida(T("{titulo}: {n} peticiones", titulo=T(VIAS[via]), n=len(registros)) + (f" ({modos})" if modos else ""))
    for fase in FASES:
        valores = [r["fases"][fase] for r in registros if fase in r["fases"]]
        if valores and (fase != "herramientas" or any(valores)):
            _linea_fase(T(NOMBRES[fase]), valores, salida)
    _linea_fase(T("hasta que empieza a hablar"), [float(r.get("hasta_oirte", 0.0)) for r in registros], salida)
    por_modo = [(m, [float(r.get("hasta_oirte", 0.0)) for r in registros if r.get("modo") == m]) for m in MODOS]
    por_modo = [(m, v) for m, v in por_modo if v]
    if len(por_modo) > 1:
        salida("  " + T("hasta que habla, por modo: {detalle}", detalle=" · ".join(f"{T(MODOS[m])} {_s(statistics.median(v))}" for m, v in por_modo)))
    medianas = {f: statistics.median([r["fases"][f] for r in registros if f in r["fases"]]) for f in HASTA_OIRTE
                if any(f in r["fases"] for r in registros)}
    total = sum(float(r.get("hasta_oirte", 0.0)) for r in registros)
    if medianas and total > 0:
        fase = max(medianas, key=lambda f: medianas[f])
        parte = sum(r["fases"].get(fase, 0.0) for r in registros) / total
        salida("  " + T("Lo que más te hace esperar: {fase} (mediana {mediana}, el {pc} de la espera)", fase=T(NOMBRES[fase]),
                        mediana=_s(medianas[fase]), pc=f"{round(parte * 100)} %"))


def _linea_llamadas(registros, salida):
    ll = resumir_llamadas(registros)
    if not ll:
        return
    salida(T("Llamadas a la IA: {n} en {p} peticiones · mediana {mediana} · la más lenta {maxima}", n=ll["n"], p=ll["peticiones"],
             mediana=_s(ll["mediana"]), maxima=_s(ll["maxima"])))
    if ll["fallidas"]:
        salida("  " + T("no llegaron bien: {detalle}", detalle=", ".join(f"{k} ×{v}" for k, v in sorted(ll["fallidas"].items()))))


# ======================= escuchas del atajo (V3c) =======================
def registro_escucha(fin, ajuste=None, silencio=None, dur=None, espera=None, tras_corte=None, hoy=None, forma=None, bajado_ms=None, voz_antes=None,
                     hora=None, bajada_ms=None, pausa=None):
    """La línea de una escucha: el modo de terminar, el día y números. Solo una bajada en falso lleva además la hora (HH:MM, para ver cuándo pasan en
    tu uso). Nada más, por construcción."""
    falsa = fin == "bajada_en_falso"
    if fin not in FINES or (fin == "oye_lina") != (forma is not None) or (forma is not None and forma not in FORMAS_OYE):
        raise ValueError(fin)
    if falsa != (bajada_ms is not None) or (hora is not None and (not falsa or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(hora)))):
        raise ValueError(fin)
    reg = {"dia": (hoy or datetime.date.today()).isoformat(), "fin": fin}
    if falsa:
        if hora is not None:
            reg["hora"] = str(hora)
        reg["bajada_ms"] = int(round(float(bajada_ms)))
        if pausa is not None:
            reg["pausa"] = round(float(pausa), 1)
    if forma is not None:
        reg["forma"] = forma
    if bajado_ms is not None:
        reg["bajado_ms"] = int(round(float(bajado_ms)))
    if voz_antes is not None:
        reg["voz_antes"] = bool(voz_antes)
    if ajuste is not None:
        reg["ajuste"] = bool(ajuste)
    for clave, valor in (("silencio", silencio), ("dur", dur), ("espera", espera), ("tras_corte", tras_corte)):
        if valor is not None:
            reg[clave] = round(float(valor), 2)
    return reg


def _anadir(archivo, reg, campos, maximo):
    """Añade una línea con solo `campos` y deja el archivo en sus últimas `maximo` líneas. Nunca falla."""
    try:
        limpio = {k: reg[k] for k in campos if k in reg}
        RUT.asegurar(archivo.parent)
        with open(archivo, "a", encoding="utf-8") as f:
            f.write(json.dumps(limpio, ensure_ascii=False) + "\n")
        if archivo.stat().st_size > maximo * 40:                    # ninguna línea ocupa menos: por debajo no puede haber de más
            lineas = archivo.read_text(encoding="utf-8").splitlines()
            if len(lineas) > maximo:
                archivo.write_text("\n".join(lineas[-maximo:]) + "\n", encoding="utf-8")
        return True
    except (OSError, TypeError, ValueError):
        return False


def apuntar_escucha(reg, archivo=None):
    """Añade la línea (solo con los campos permitidos) y recorta el archivo a las últimas MAX_LINEAS_ESCUCHAS. Nunca falla. La hora solo la lleva una
    bajada en falso: en las demás escuchas no entra aunque venga."""
    campos = CAMPOS_ESCUCHA if isinstance(reg, dict) and reg.get("fin") == "bajada_en_falso" else tuple(c for c in CAMPOS_ESCUCHA if c not in CAMPOS_FALSA)
    return _anadir(archivo or ARCHIVO_ESCUCHAS, reg, campos, MAX_LINEAS_ESCUCHAS)


def leer_escuchas(archivo=None, dias=DIAS_ESCUCHA, hoy=None):
    """Las escuchas de los últimos `dias` días (hoy incluido)."""
    archivo = archivo or ARCHIVO_ESCUCHAS
    desde = ((hoy or datetime.date.today()) - datetime.timedelta(days=dias - 1)).isoformat()
    try:
        lineas = archivo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for linea in lineas:
        try:
            d = json.loads(linea)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("fin") in FINES and isinstance(d.get("dia"), str) and d["dia"] >= desde:
            out.append(d)
    return out


def _mediana(xs):
    return statistics.median(xs) if xs else None


def resumir_escuchas(registros):
    """Por cada valor de silencio con el ajuste activo: cuántas cortó solo, cuántas acabaste pulsando, «No te he oído», tope, posibles cortes a destiempo y
    pulsaciones ignoradas; y las de doble pulsación (ajuste apagado)."""
    oye = resumir_oye([r for r in registros if r["fin"] == "oye_lina"])
    falsas = resumir_falsas([r for r in registros if r["fin"] == "bajada_en_falso"])
    registros = [r for r in registros if r["fin"] not in ("oye_lina", "bajada_en_falso")]
    con: dict = {}
    sin = []
    ignoradas = sum(1 for r in registros if r["fin"] == "pulsacion_ignorada")
    for r in registros:
        if r["fin"] == "pulsacion_ignorada":
            continue
        if r.get("ajuste"):
            con.setdefault(r.get("silencio"), []).append(r)
        else:
            sin.append(r)
    bloques = []
    for silencio, rs in sorted(con.items(), key=lambda x: (x[0] is None, x[0] or 0)):
        por = {f: [r for r in rs if r["fin"] == f] for f in ("silencio", "pulsacion", "nada", "tope")}
        esperas = [r["espera"] for r in por["silencio"] if "espera" in r]
        bloques.append({"silencio": silencio, "n": len(rs), "por": {f: len(v) for f, v in por.items()},
                        "espera_corte": (statistics.mean(esperas) if esperas else None, _mediana(esperas)),
                        "espera_pulsando": _mediana([r["espera"] for r in por["pulsacion"] if "espera" in r]),
                        "a_destiempo": sum(1 for r in rs if "tras_corte" in r)})
    return {"n": len(registros) - ignoradas, "ignoradas": ignoradas, "con": bloques, "oye": oye, "falsas": falsas,
            "sin": {"n": len(sin), "dur": statistics.mean([r["dur"] for r in sin if "dur" in r]) if any("dur" in r for r in sin) else None}}


def resumir_oye(registros):
    """V14a: las activaciones de «Oye Lina» con algo sonando. «Con el sonido alto»: las de una frase (no se baja nunca) y las de dos tiempos en que
    empezaste a hablar antes de que bajara, sobre las que llevaban orden. Más de 1 de cada 5 es la mitad del criterio para V6."""
    por = {f: [r for r in registros if r.get("forma") == f] for f in FORMAS_OYE}
    antes = sum(1 for r in por["dos_tiempos"] if r.get("voz_antes"))
    con_orden = len(por["una_frase"]) + len(por["dos_tiempos"])
    alto = len(por["una_frase"]) + antes
    return {"n": len(registros), "por": {f: len(v) for f, v in por.items()}, "voz_antes": antes, "con_orden": con_orden, "alto": alto,
            "bajado_ms": _mediana([r["bajado_ms"] for r in por["dos_tiempos"] if isinstance(r.get("bajado_ms"), (int, float))]),
            "supera": con_orden > 0 and alto * 5 > con_orden}


def resumir_falsas(registros):
    """V6: las bajadas del sonido al oír una voz que no era para Lina: cuántas, cuánto duraron (mediana), el día con más y cuántas pausas llegaron
    al tope (conversación larga)."""
    dur = [r["bajada_ms"] for r in registros if isinstance(r.get("bajada_ms"), (int, float))]
    por_dia: dict = {}
    for r in registros:
        por_dia[r["dia"]] = por_dia.get(r["dia"], 0) + 1
    dia = max(sorted(por_dia), key=lambda d: por_dia[d]) if por_dia else None
    return {"n": len(registros), "ms": _mediana(dur), "dias": len(por_dia), "dia_max": dia, "max": por_dia.get(dia, 0),
            "al_tope": sum(1 for r in registros if isinstance(r.get("pausa"), (int, float)) and r["pausa"] >= 60)}


def _informe_falsas(f, salida):
    if not f["n"]:
        return
    ms = "-" if f["ms"] is None else _s(f["ms"] / 1000)
    salida(T("Bajadas del sonido en falso (manos libres, la voz no era para Lina): {n} en {d} días   duraron {ms} (mediana)", n=f["n"], d=f["dias"],
             ms=ms))
    salida("  " + T("el día con más: {dia}, {n}   ·   veces que la pausa llegó al tope (conversación larga): {t}", dia=f["dia_max"], n=f["max"],
                    t=f["al_tope"]))


def _informe_oye(o, salida):
    if not o["n"]:
        return
    salida(T("«Oye Lina» con algo sonando: {n}", n=o["n"]))
    salida("  " + T("de una frase (todo con el sonido alto)   {n}  ({pc})", n=o["por"]["una_frase"], pc=_pc(o["por"]["una_frase"], o["n"])))
    ms = "-" if o["bajado_ms"] is None else f"{round(o['bajado_ms'])} ms"
    salida("  " + T("en dos tiempos                          {n}  ({pc})   bajó {ms} tras el pitido (mediana)", n=o["por"]["dos_tiempos"],
                    pc=_pc(o["por"]["dos_tiempos"], o["n"]), ms=ms))
    salida("    " + T("empezaste a hablar antes de que bajara {n}", n=o["voz_antes"]))
    salida("  " + T("sin orden                               {n}", n=o["por"]["sin_orden"]))
    salida("  → " + T("Con el sonido alto: {a} de {m} con orden ({pc}); V6 haría falta por encima de 1 de cada 5.", a=o["alto"], m=o["con_orden"],
                      pc=_pc(o["alto"], o["con_orden"])))


def _pc(n, total):
    return f"{round(100 * n / total)} %" if total else "-"


def _seg(x):
    return "-" if x is None else _s(x)


def principal_escucha(argv, salida=print, archivo=None, hoy=None):
    dias = DIAS_ESCUCHA
    if argv:
        try:
            dias = int(argv[0])
            if not 1 <= dias <= 365:
                raise ValueError
        except ValueError:
            salida(T("Uso:  lina tiempos escucha [días]   (por defecto, los últimos {d})", d=DIAS_ESCUCHA))
            return 2
    archivo = archivo or ARCHIVO_ESCUCHAS
    r = resumir_escuchas(leer_escuchas(archivo, dias, hoy))
    if not r["n"] and not r["ignoradas"] and not r["oye"]["n"] and not r["falsas"]["n"]:
        salida(T("Todavía no hay escuchas del atajo apuntadas en los últimos {d} días.", d=dias))
        return 0
    salida(T("Escuchas con el atajo, últimos {d} días: {n}", d=dias, n=r["n"]))
    for b in r["con"]:
        n = b["n"]
        salida("  " + T("Con fin por silencio ({s}): {n}", s=_seg(b["silencio"]), n=n))
        salida("    " + T("cortó solo al callarte          {n}  ({pc})   espera media {media} · mediana {mediana}", n=b["por"]["silencio"],
                             pc=_pc(b["por"]["silencio"], n), media=_seg(b["espera_corte"][0]), mediana=_seg(b["espera_corte"][1])))
        salida("    " + T("acabaste pulsando               {n}  ({pc})   pulsaste {s} después de tu voz (mediana)", n=b["por"]["pulsacion"],
                             pc=_pc(b["por"]["pulsacion"], n), s=_seg(b["espera_pulsando"])))
        salida("    " + T("«No te he oído»                 {n}  ({pc})", n=b["por"]["nada"], pc=_pc(b["por"]["nada"], n)))
        salida("    " + T("tope de 60 s                    {n}  ({pc})", n=b["por"]["tope"], pc=_pc(b["por"]["tope"], n)))
        salida("    " + T("posibles cortes a destiempo     {n}   (volviste a pulsar menos de {s} después de un corte)", n=b["a_destiempo"], s=_s(TRAS_CORTE_MAX)))
    if r["ignoradas"]:
        salida("  " + T("Pulsaciones justo después de un corte (ignoradas): {n}", n=r["ignoradas"]))
    if r["sin"]["n"]:
        salida("  " + T("Con doble pulsación: {n}   duración media {dur}", n=r["sin"]["n"], dur=_seg(r["sin"]["dur"])))
    _informe_oye(r["oye"], salida)
    _informe_falsas(r["falsas"], salida)
    salida(T("Se guardan solo el modo de terminar, el día y tiempos en {archivo}; lo borras con:  lina olvidar tiempos", archivo=archivo))
    return 0


# ======================= llamadas a la IA y caché (V4a) =======================
def registro_llamada(modelo, res, seg, uso=None, pref=0, conv=0, huella="", repite=None, pago=False, hoy=None, motivo="normal", tras=""):
    """La línea de una llamada: el modelo, cómo acabó y números. Nunca texto de la petición ni de las instrucciones (de ellas, solo el tamaño y la huella)."""
    uso = uso if isinstance(uso, dict) else {}

    def entero(k):
        v = uso.get(k)
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    reg = {"dia": (hoy or datetime.date.today()).isoformat(), "modelo": str(modelo)[:60], "res": str(res)[:12], "seg": round(float(seg), 3),
           "pref": int(pref), "conv": int(conv), "huella": str(huella)[:8], "pago": bool(pago), "motivo": motivo if motivo in MOTIVOS else "otro"}
    for campo, k in (("ent", "promptTokenCount"), ("cache", "cachedContentTokenCount"), ("sal", "candidatesTokenCount"), ("raz", "thoughtsTokenCount")):
        if entero(k) is not None:
            reg[campo] = entero(k)
    if repite is not None:
        reg["repite"] = round(float(repite), 1)
    if tras:
        reg["tras"] = str(tras)[:40]          # el modelo que no respondió antes que este en la misma petición, y por qué («gemini-4-hydrogen:diario»)
    return reg


def apuntar_llamada(reg, archivo=None):
    return _anadir(archivo or ARCHIVO_LLAMADAS, reg, CAMPOS_LLAMADA, MAX_LINEAS_LLAMADAS)


def leer_llamadas(archivo=None, dias=DIAS_IA, hoy=None):
    archivo = archivo or ARCHIVO_LLAMADAS
    desde = ((hoy or datetime.date.today()) - datetime.timedelta(days=dias - 1)).isoformat()
    try:
        lineas = archivo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for linea in lineas:
        try:
            d = json.loads(linea)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("dia"), str) and d["dia"] >= desde and isinstance(d.get("seg"), (int, float)):
            out.append(d)
    return out


def _cuartiles(regs, clave):
    """(el cuarto más bajo, el cuarto más alto) de regs ordenados por `clave`."""
    orden = sorted(regs, key=lambda r: r[clave])
    q = len(orden) // 4
    return (orden[:q], orden[-q:]) if q else ([], [])


def resumir_ia(registros, precio=None):
    """Por modelo: si la caché se aprovecha (en las llamadas cuyo principio se repite y en las nuevas), cuánto ahorra en tiempo, cuánto pesa el tamaño y qué
    toca según el criterio de la fila V4. `precio(modelo, ent, sal, raz, cache)` → dólares (presupuesto.coste_usd); None = sin coste."""
    por: dict = {}
    for r in registros:
        if r.get("res") == "ok" and isinstance(r.get("ent"), int) and r["ent"] > 0:
            por.setdefault(r.get("modelo", "?"), []).append(r)
    out = []
    for modelo, todas in sorted(por.items(), key=lambda x: -len(x[1])):
        rs = [r for r in todas if r.get("motivo") != MOTIVO_APARTE]      # `lina fuentes medir`: cientos de llamadas seguidas con el mismo principio falsearían la caché y el tamaño
        medida = len(todas) - len(rs)
        if not rs:
            out.append({"modelo": modelo, "n": 0, "medida": medida})
            continue
        n = len(rs)
        rep = [r for r in rs if "repite" in r]
        nuevas = [r for r in rs if "repite" not in r]

        def parte_cache(xs):
            ent = sum(r["ent"] for r in xs)
            return (sum(r.get("cache", 0) for r in xs) / ent) if ent else None
        caracteres = [r["ent"] / (r["pref"] + r["conv"]) for r in rs if r.get("pref", 0) + r.get("conv", 0) > 0]
        tok_por_car = statistics.median(caracteres) if caracteres else 0.25
        principio = statistics.median([r["pref"] * tok_por_car for r in rs]) if rs else 0
        con = [r for r in rs if r.get("cache", 0) > 0]
        sin = [r for r in rs if not r.get("cache")]
        bajo, alto = _cuartiles(rs, "ent")
        dif = (statistics.median([r["seg"] for r in alto]) - statistics.median([r["seg"] for r in bajo])) if bajo and alto else None
        coste = coste_entrada = coste_ideal = None
        if precio:
            pagadas = [r for r in rs if r.get("pago")]
            if pagadas:
                coste = sum(precio(modelo, r["ent"], r.get("sal", 0), r.get("raz", 0), r.get("cache", 0)) for r in pagadas)
                coste_entrada = coste - sum(precio(modelo, 0, r.get("sal", 0), r.get("raz", 0), 0) for r in pagadas)
                coste_ideal = sum(precio(modelo, r["ent"], r.get("sal", 0), r.get("raz", 0), max(r.get("cache", 0), min(r["ent"], int(r["pref"] * tok_por_car))))
                                  for r in pagadas)
        cache_rep = parte_cache(rep)
        decide_cache = None if len(rs) < MIN_LLAMADAS_CACHE or not rep else ("arreglar" if cache_rep < UMBRAL_CACHE else "bien")
        parte_entrada = (coste_entrada / coste) if coste else None
        if len(rs) < MIN_LLAMADAS_TAMANO:
            decide_tamano = None
        else:
            lento = principio > UMBRAL_PRINCIPIO_TOKENS and dif is not None and dif >= UMBRAL_DIFERENCIA_SEG
            caro = parte_entrada is not None and parte_entrada > UMBRAL_PARTE_ENTRADA
            decide_tamano = "aligerar" if lento or caro else "no tocar"
        motivos: dict = {}
        for r in rs:                                                     # la medida no entra aquí: va aparte, en «medida»
            m = motivos.setdefault(r.get("motivo", "sin_motivo"), [0, 0])
            m[0] += 1
            m[1] += r["ent"]
        out.append({"modelo": modelo, "n": n, "medida": medida, "motivos": motivos, "con_cache": len(con), "cache_total": parte_cache(rs), "repetidas": len(rep), "cache_repetidas": cache_rep,
                    "nuevas": len(nuevas), "cache_nuevas": parte_cache(nuevas), "ent_mediana": statistics.median([r["ent"] for r in rs]),
                    "principio": principio, "tok_por_car": tok_por_car,
                    "seg_con": statistics.median([r["seg"] for r in con]) if con else None, "seg_sin": statistics.median([r["seg"] for r in sin]) if sin else None,
                    "diferencia_tamano": dif, "coste": coste, "coste_ideal": coste_ideal, "parte_entrada": parte_entrada,
                    "decide_cache": decide_cache, "decide_tamano": decide_tamano})
    return out


def registro_comprobacion(origen, res, intentos, seg, pago=False, hoy=None):
    """La línea de una comprobación de R3: nunca el tema ni la pregunta."""
    return {"dia": (hoy or datetime.date.today()).isoformat(), "origen": "prueba" if origen == "prueba" else "real", "res": str(res)[:14], "intentos": int(intentos),
            "seg": round(float(seg), 3), "pago": bool(pago)}


def apuntar_comprobacion(reg, archivo=None):
    return _anadir(archivo or ARCHIVO_COMPROBACIONES, reg, CAMPOS_COMPROBACION, MAX_LINEAS_COMPROBACIONES)


def leer_comprobaciones(archivo=None):
    try:
        lineas = (archivo or ARCHIVO_COMPROBACIONES).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for linea in lineas:
        try:
            d = json.loads(linea)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("origen") in ("real", "prueba") and isinstance(d.get("res"), str):
            out.append(d)
    return out


def resumir_comprobaciones(registros):
    """Por origen, cuántas y cuántas sin veredicto; y la regla del 8 % sobre las primeras comprobaciones de uso real, en orden."""
    por = {o: [r for r in registros if r["origen"] == o] for o in ("real", "prueba")}
    fallos = {o: sum(r["res"] == "sin_veredicto" for r in rs) for o, rs in por.items()}
    validas = [r for r in por["real"] if str(r.get("dia", "")) >= INICIO_REGLA_FUENTES]
    primeras = validas[:PRIMERAS_COMPROBACIONES]
    en_primeras = sum(r["res"] == "sin_veredicto" for r in primeras)
    return {"n": {o: len(rs) for o, rs in por.items()}, "fallos": fallos, "primeras": len(primeras), "en_primeras": en_primeras, "aviso": en_primeras > MAX_SIN_VEREDICTO,
            "antes": len(por["real"]) - len(validas)}


def informe_comprobaciones(salida, archivo=None, apuntando=True):
    registros = leer_comprobaciones(archivo)
    if not registros:
        if not apuntando:
            salida(T("Fuentes: las comprobaciones no se apuntan con privacidad.registrar_tiempos apagado, así que la regla del 8 % no tiene datos."))
        return
    r = resumir_comprobaciones(registros)
    salida(T("Fuentes, uso real: {n} comprobaciones, {f} sin veredicto ({pc}).", n=r["n"]["real"], f=r["fallos"]["real"], pc=_pc(r["fallos"]["real"], r["n"]["real"])))
    salida(T("Fuentes, pruebas (lina fuentes probar y las medidas): {n}, {f} sin veredicto ({pc}); no cuentan para la regla.", n=r["n"]["prueba"],
             f=r["fallos"]["prueba"], pc=_pc(r["fallos"]["prueba"], r["n"]["prueba"])))
    if r["antes"]:
        salida(T("La regla del 8 % cuenta desde el {dia}: {n} de uso real de antes no entran.", dia=INICIO_REGLA_FUENTES, n=r["antes"]))
    if r["aviso"]:
        salida("→ " + T("Regla del 8 %: {f} sin veredicto en las primeras {n} de uso real: supera el 8 %, para y revisa.", f=r["en_primeras"], n=r["primeras"]))
    elif r["primeras"] < PRIMERAS_COMPROBACIONES:
        salida("→ " + T("Regla del 8 %: llevas {n} de {t} de uso real. El aviso solo salta con {m} fallos: que no salte todavía no significa que vaya bien.", n=r["primeras"],
                        t=PRIMERAS_COMPROBACIONES, m=MAX_SIN_VEREDICTO + 1))
    else:
        salida("→ " + T("Regla del 8 %: {f} sin veredicto en las primeras {n} de uso real: dentro del límite.", f=r["en_primeras"], n=r["primeras"]))


def _pct(x):
    return "-" if x is None else f"{round(100 * x)} %"


DECISIONES = {"arreglar": N_("menos del 30 % desde la caché aunque el principio se repite: toca V4b (dejar estable el principio)"),
              "bien": N_("la caché ya sirve el 30 % o más cuando el principio se repite: no se toca"),
              "aligerar": N_("el tamaño pesa, pero V4c (pasar reglas a sus grupos) ya se probó y se descartó el 2 de noviembre: ahorraba un 2 % y cambió una "
                             "respuesta. No se toca salvo que cambie el gasto"),
              "no tocar": N_("el tamaño no pesa lo bastante: no se aligeran las instrucciones")}


def _linea_de_medidas(salida):
    """Lo gastado en medidas este mes, aparte de tu uso real (no cuenta para tu tope)."""
    try:
        from lina.nucleo import presupuesto as PRES
        salida(T("Medidas con la clave de pago este mes: {g} € de {t} € (van aparte: no cuentan para tu tope de uso real).",
                 g=f"{PRES.medidas_eur():.2f}".replace(".", ","), t=f"{PRES.TOPE_MEDIDAS_EUR:.2f}".replace(".", ",")))
    except Exception:
        pass


def resumir_v5a(registros):
    """V5a: de las peticiones cuya respuesta escribió una llamada a fondo (empezaran a fondo o pasaran a fondo a mitad), la mediana de esa llamada
    (todas, las largas y las cortas) y lo que se ganaría hablando por frases: por petición, su última llamada menos la mediana de las cortas (nunca
    menos de 0); la puerta mira la mediana de eso. Las respondidas en rápido se cuentan aparte, solo para ver. Solo cuentan los registros con el modo
    de la llamada (desde el 2026-12-08): los de antes miraban cómo empezaba la petición y dejaban fuera lo que pasaba a fondo a mitad."""
    filas: list = []
    rapidas: list = []
    for r in registros:
        u = numeros_de_ultima(r.get("ultima"))
        if not u or len(u) < 3:
            continue
        (filas if u[2] else rapidas).append((u[0], u[1], float(r.get("t") or 0)))
    cortas = [s for s, sal, _ in filas if sal is not None and sal < V5_CORTA_TOKENS]
    largas = [s for s, sal, _ in filas if sal is not None and sal >= V5_CORTA_TOKENS]
    ref = _mediana(cortas)
    ganancia = _mediana([max(0.0, s - ref) for s, _, _ in filas]) if ref is not None and filas else None
    dias = (max(t for _, _, t in filas) - min(t for _, _, t in filas)) / 86400 if filas else 0.0
    if ganancia is None:
        decide = "faltan_datos"
    else:
        decide = "pasa" if ganancia >= V5_PUERTA_SEG else "no_pasa"
    return {"n": len(filas), "mediana": _mediana([s for s, _, _ in filas]), "largas": len(largas), "mediana_larga": _mediana(largas),
            "cortas": len(cortas), "referencia": ref, "ganancia": ganancia, "dias": dias, "decide": decide,
            "rapidas": len(rapidas), "mediana_rapida": _mediana([s for s, _, _ in rapidas]),
            "rapidas_largas": len([1 for _, sal, _ in rapidas if sal is not None and sal >= V5_CORTA_TOKENS])}


DECISIONES_V5 = {"pasa": N_("pasa: se puede seguir con V5b, hablar por frases."),
                 "no_pasa": N_("no pasa: V5 se descarta con este dato."),
                 "faltan_datos": N_("aún no se puede leer (falta alguna respuesta corta a fondo).")}


def informe_v5a(salida, archivo=None, dias=DIAS_IA, ahora=None):
    """V5a en  lina tiempos ia: la última llamada de las peticiones a fondo y la puerta de V5. Solo números, de tiempos.jsonl."""
    v = resumir_v5a(leer(archivo or ARCHIVO, dias=dias, ahora=ahora))
    if not v["n"]:
        salida(T("Respuesta por frases (V5a): aún no hay peticiones a fondo con su última llamada apuntada."))
        _linea_rapidas_v5a(v, salida)
        return v
    salida(T("Respuesta por frases (V5a): {n} peticiones a fondo en {d} días", n=v["n"], d=f"{v['dias']:.1f}".replace(".", ",")))
    salida("  " + T("la llamada que escribe la respuesta: mediana {m} · largas (≥{t} tokens) {n}, mediana {s}", m=_seg(v["mediana"]),
                    t=V5_CORTA_TOKENS, n=v["largas"], s=_seg(v["mediana_larga"])))
    salida("  " + T("cortas {c}, mediana {r} · lo que se ganaría hablando por frases: mediana {g}", c=v["cortas"], r=_seg(v["referencia"]),
                    g=_seg(v["ganancia"])))
    salida("  → " + T("Puerta de V5 (al menos 1 s): ") + T(DECISIONES_V5[v["decide"]]))
    if v["dias"] < V5_DIAS_MEDIDA:
        salida("    " + T("Con menos de {d} días de datos es provisional: la medida es de una semana.", d=V5_DIAS_MEDIDA))
    _linea_rapidas_v5a(v, salida)
    return v


def _linea_rapidas_v5a(v, salida):
    if v["rapidas"]:
        salida("  " + T("aparte, respondidas en rápido: {n}, mediana {m}, largas {l} (no cuentan para la puerta)", n=v["rapidas"],
                        m=_seg(v["mediana_rapida"]), l=v["rapidas_largas"]))


def principal_ia(argv, salida=print, archivo=None, hoy=None, precio=None, archivo_tiempos=None, ahora=None):
    dias = DIAS_IA
    if argv:
        try:
            dias = int(argv[0])
            if not 1 <= dias <= 365:
                raise ValueError
        except ValueError:
            salida(T("Uso:  lina tiempos ia [días]   (por defecto, los últimos {d})", d=DIAS_IA))
            return 2
    archivo = archivo or ARCHIVO_LLAMADAS
    if precio is None:
        try:
            from lina.nucleo import presupuesto as PRES
            precio = lambda m, ent, sal, raz, cache: PRES.coste_usd(m, m, ent, sal, raz, cache)     # noqa: E731
        except Exception:
            precio = None
    modelos = resumir_ia(leer_llamadas(archivo, dias, hoy), precio)
    try:
        from lina.nucleo import ajustes as AJ
        apuntando = AJ.actuales(log=lambda m: None).get("privacidad", "registrar_tiempos")
    except Exception:
        apuntando = True
    informe_comprobaciones(salida, archivo.with_name(ARCHIVO_COMPROBACIONES.name), apuntando)      # junto al de llamadas
    if not modelos:
        salida(T("Todavía no hay llamadas a la IA apuntadas en los últimos {d} días.", d=dias))
        informe_v5a(salida, archivo_tiempos or archivo.with_name(ARCHIVO.name), dias, ahora)
        _linea_de_medidas(salida)
        return 0
    salida(T("Llamadas a la IA, últimos {d} días (solo las que respondieron):", d=dias))
    for m in modelos:
        if not m["n"]:
            salida(f"  {m['modelo']}: " + T("solo {n} llamadas de medida, que no cuentan para decidir", n=m["medida"]))
            continue
        salida(f"  {m['modelo']}: " + T("{n} llamadas · entrada mediana {ent} tokens · principio fijo ~{p} tokens ({c} tokens por carácter)",
                                       n=m["n"], ent=round(m["ent_mediana"]), p=round(m["principio"]), c=f"{m['tok_por_car']:.2f}".replace(".", ",")))
        if m["medida"]:
            salida("    " + T("aparte: {n} llamadas de medida, que no cuentan para decidir", n=m["medida"]))
        salida("    " + T("por motivo: {detalle}", detalle=" · ".join(f"{k} {v[0]} ({v[1]} tokens)" for k, v in sorted(m["motivos"].items(), key=lambda x: -x[1][1]))))
        salida("    " + T("caché: {con} llamadas la usaron · desde la caché {total} de los tokens de entrada", con=m["con_cache"], total=_pct(m["cache_total"])))
        salida("    " + T("    con el mismo principio en menos de 5 min: {n} llamadas, {pc} desde la caché", n=m["repetidas"], pc=_pct(m["cache_repetidas"])))
        salida("    " + T("    con un principio nuevo: {n} llamadas, {pc} desde la caché", n=m["nuevas"], pc=_pct(m["cache_nuevas"])))
        salida("    " + T("tiempo (mediana): con caché {con} · sin caché {sin} · el cuarto más grande tarda {dif} más que el más pequeño",
                          con=_seg(m["seg_con"]), sin=_seg(m["seg_sin"]), dif=_seg(m["diferencia_tamano"])))
        if m["coste"] is not None:
            salida("    " + T("con la clave de pago: {c:.4f} $ ({pe} por la entrada); con todo el principio desde la caché sería {i:.4f} $",
                              c=m["coste"], pe=_pct(m["parte_entrada"]), i=m["coste_ideal"]))
        if m["decide_cache"]:
            salida("    → " + T("Caché: ") + T(DECISIONES[m["decide_cache"]]))
        else:
            salida("    → " + T("Caché: hacen falta al menos {n} llamadas (y alguna con el principio repetido) para decidir.", n=MIN_LLAMADAS_CACHE))
        if m["decide_tamano"]:
            salida("    → " + T("Tamaño: ") + T(DECISIONES[m["decide_tamano"]]))
        else:
            salida("    → " + T("Tamaño: hacen falta al menos {n} llamadas para decidir.", n=MIN_LLAMADAS_TAMANO))
    informe_v5a(salida, archivo_tiempos or archivo.with_name(ARCHIVO.name), dias, ahora)
    salida(T("Se guardan solo números, el modelo y una huella del principio en {archivo}; lo borras con:  lina olvidar tiempos", archivo=archivo))
    _linea_de_medidas(salida)
    return 0


REPETIDA_SEG = 300                   # B0: la misma frase (su huella) otra vez antes de esto cuenta como petición repetida


def resumir_peso(registros):
    """B0: lo pesadas que han sido las peticiones con los números nuevos (desde el 2026-12-08). None si no hay ninguna."""
    rs = sorted([r for r in registros if r.get("fin") in ("respuesta", "hecho", "comprobado", "no_consta", "duda", "pendiente", "directa")],
                key=lambda r: float(r.get("t") or 0))
    if not rs:
        return None
    ia = [r for r in rs if r["fin"] != "directa"]

    def num(r, k):
        v = r.get(k, 0)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
    acciones = [num(r, "acciones") for r in ia]
    dichos = [num(r, "dichos") for r in rs]
    repetidas = sum(1 for a, b in zip(rs, rs[1:]) if a.get("huella") and a.get("huella") == b.get("huella")
                    and 0 <= float(b.get("t") or 0) - float(a.get("t") or 0) <= REPETIDA_SEG)
    fines: dict[str, int] = {}
    for r in rs:
        fines[r["fin"]] = fines.get(r["fin"], 0) + 1
    p90 = (lambda xs: sorted(xs)[int(0.9 * (len(xs) - 1))] if xs else 0)
    return {"n": len(rs), "ia": len(ia), "acciones": (_mediana(acciones) or 0, p90(acciones)), "con_error": sum(1 for r in ia if num(r, "errores")),
            "errores": sum(num(r, "errores") for r in ia), "bloqueadas": sum(num(r, "bloqueadas") for r in ia), "repetidas_acc": sum(num(r, "repetidas") for r in ia),
            "escaladas": sum(1 for r in ia if num(r, "escalo")), "avisos": sum(num(r, "avisos") for r in rs), "dichos": (_mediana(dichos) or 0, p90(dichos)),
            "fines": fines, "repetidas": repetidas}


_NOMBRES_FIN = {"respuesta": N_("solo respuesta"), "hecho": N_("hecho"), "comprobado": N_("hecho y comprobado"), "no_consta": N_("sustituida por lo que consta"),
                "duda": N_("con duda"), "pendiente": N_("pendiente de tu «sí»"), "directa": N_("directas")}


def principal_peso(argv, salida=print, archivo=None, ahora=None):
    """B0:  lina tiempos peso [días]: lo pesada que ha sido Lina, con números (para comparar antes y después de cada cambio)."""
    dias = DIAS_TIEMPOS
    if argv:
        try:
            dias = int(argv[0])
            if not 1 <= dias <= 365:
                raise ValueError
        except ValueError:
            salida(T("Uso:  lina tiempos peso [días]   (por defecto, los últimos {d})", d=DIAS_TIEMPOS))
            return 2
    p = resumir_peso(leer(archivo or ARCHIVO, dias=dias, ahora=ahora))
    if not p:
        salida(T("Todavía no hay peticiones con estos números (se apuntan desde la versión que los mide)."))
        return 0
    salida(T("Lo pesada que ha sido, últimos {d} días: {n} peticiones ({ia} con la IA)", d=dias, n=p["n"], ia=p["ia"]))
    salida("  " + T("acciones por petición: mediana {m} · p90 {p}", m=p["acciones"][0], p=p["acciones"][1]))
    salida("  " + T("con algún error de verdad: {n} ({pc}) · errores {e} · no ejecutadas {b} · repetidas igual {r}", n=p["con_error"],
                    pc=_pc(p["con_error"], p["ia"]), e=p["errores"], b=p["bloqueadas"], r=p["repetidas_acc"]))
    salida("  " + T("insistió a fondo: {n} ({pc}) · avisos dichos a mitad: {a}", n=p["escaladas"], pc=_pc(p["escaladas"], p["ia"]), a=p["avisos"]))
    salida("  " + T("lo que dice al final: mediana {m} caracteres · p90 {p}", m=round(p["dichos"][0]), p=p["dichos"][1]))
    salida("  " + T("cómo acabó: {detalle}", detalle=" · ".join(f"{T(_NOMBRES_FIN[k])} {v}" for k, v in p["fines"].items())))
    salida("  " + T("peticiones repetidas (la misma frase en menos de 5 min): {n}", n=p["repetidas"]))
    salida(T("Solo números y una huella de cada frase que no deja saber cuál era, en {archivo}", archivo=archivo or ARCHIVO))
    return 0


def principal(argv, salida=print, archivo=None, archivo_escuchas=None, ahora=None):
    if argv[:1] == ["escucha"]:
        return principal_escucha(argv[1:], salida, archivo_escuchas)
    if argv[:1] == ["peso"]:
        return principal_peso(argv[1:], salida, archivo, ahora)
    if argv[:1] == ["ia"]:
        return principal_ia(argv[1:], salida)
    dias = DIAS_TIEMPOS
    if argv:
        try:
            dias = int(argv[0])
            if not 1 <= dias <= 365:
                raise ValueError
        except ValueError:
            salida(T("Uso:  lina tiempos [días]   (resume las peticiones de los últimos días; por defecto 14)   |   lina tiempos escucha [días]   |   "
                     "lina tiempos ia [días]   |   lina tiempos peso [días]"))
            return 2
    todos = leer(archivo, dias=dias, ahora=ahora)
    registros = [r for r in todos if via_de(r)]
    if not registros:
        salida(T("Todavía no hay tiempos medidos. Habla con Lina un rato y vuelve a probar. (Se guardan solo números, nunca lo que dices; "
                 "se desactiva con:  lina config poner privacidad.registrar_tiempos no)"))
        return 0
    primero, ultimo = (time.strftime("%Y-%m-%d", time.localtime(float(r.get("t") or 0))) for r in (registros[0], registros[-1]))
    salida(T("Tiempos de los últimos {d} días (del {desde} al {hasta}): {n} peticiones.", d=dias, desde=primero, hasta=ultimo, n=len(registros)))
    for via in VIAS:
        _bloque(via, [r for r in registros if via_de(r) == via], salida)
    _linea_llamadas(registros, salida)
    if len(todos) > len(registros):
        salida(T("Sin contar: {n} registros antiguos sin origen ni voz (pueden ser del banco, lina probar-ia).", n=len(todos) - len(registros)))
    escuchas = leer_escuchas(archivo_escuchas)
    if escuchas:
        salida(T("Escuchas con el atajo en los últimos {d} días: {n} (el detalle:  lina tiempos escucha)", d=DIAS_ESCUCHA,
                 n=sum(1 for e in escuchas if e["fin"] not in ("pulsacion_ignorada", "bajada_en_falso"))))
    salida(T("Solo se guardan números, en {archivo}", archivo=archivo or ARCHIVO))
    salida(T("Se borran con:  lina olvidar tiempos"))
    return 0
