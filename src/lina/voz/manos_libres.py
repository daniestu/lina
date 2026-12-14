# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Manos libres (E2): decir «Oye Lina, …» y que te atienda sin pulsar nada.

Cómo funciona (todo en tu ordenador):
  1. El micrófono se escucha SIEMPRE, pero el sonido NO se guarda ni se envía a ningún sitio. Un detector de voz muy simple (volumen) corta el
     audio en frases.
  2. Cada frase la pasa Whisper (local) a texto. Si empieza por la palabra de activación («oye lina», «escucha lina», «hey lina»…), lo que
     sigue es tu orden. Si no, se tira: no se guarda, no se envía.
  3. Solo la orden (ya en texto) llega al asistente, igual que si la hubieras dicho pulsando el atajo.

Seguridad: lo que pide confirmación (borrar, instalar, gastar…) NO se puede confirmar con la voz en manos libres: ahí hay que pulsar el atajo
(así una voz de la tele o de otra persona no puede autorizar nada). Cancelar sí se puede por voz.

Configuración: config.toml, secciones [asistente] y [activacion] (nombre, variantes, tiempos, sensibilidad); ver ajustes.py. Se relee sola al cambiarla; el nombre también se cambia por voz
(«a partir de ahora te llamas Jarvis»).

Pruebas sin micrófono:
    lina manos-libres probar "oye lina abre firefox"     → dice si se activaría y qué orden entendería
    lina manos-libres eco                                 → instala la cancelación de eco (no oye lo que suena por los altavoces)
    lina manos-libres nivel                               → mide el ruido de tu habitación y tu voz y recomienda la sensibilidad
"""
import collections
import difflib
import queue
import re
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

import numpy as np
from typing import Any
from lina.nucleo import ajustes as AJ
from lina.nucleo import idioma as IDI
from lina.nucleo import plataforma as PL
from lina.nucleo import rutas as RUT
from lina.nucleo.idioma import T

FRECUENCIA = 16000
BLOQUE = 480                      # 30 ms por bloque de audio

PREDETERMINADOS = {
    "activo": "si",               # si / no
    "nombre": "lina",
    "alias": "",                  # otros nombres que también valen, separados por comas
    "prefijos": "oye, escucha, hey, ey, eh, hola, oiga, atiende, despierta, ok, vale, oie, listen, hi, hello, okay",
    "sin_prefijo": "si",          # si: vale decir solo «Lina, …» al principio de la frase
    "seguimiento": "8",           # V17: segundos para contestar sin el nombre cuando Lina espera tu respuesta (solo por manos libres, nunca con el atajo; 0 = nunca)
    "espera_orden": "6",          # segundos que espera tu orden tras decir solo «Oye Lina»
    "en_juegos": "no",            # si: también escucha mientras juegas
    "sensibilidad": "0.012",      # volumen mínimo para considerar que hablas (más alto = menos sensible)
    "eco": "auto",                # auto: si has instalado la cancelación de eco (lina manos-libres eco), usa ese micrófono; no: nunca
    "registro_ruido": "no",       # si: apunta en el registro lo que oye y descarta (por defecto NO se apunta nada de lo que no va para mí)
    "indicador": "si",            # si: resplandor en los bordes de la pantalla mientras te escucha, piensa o habla (indicador.py)
    "indicador_color": "azul",    # color al escucharte: azul, rojo, verde, morado, naranja, amarillo, rosa, cian, blanco o #rrggbb
    "indicador_grosor": "40",     # píxeles que entra el resplandor desde el borde
    "indicador_intensidad": "1.0", # lo fuerte que brilla: 0.1 casi invisible … 1 normal … 2 muy fuerte
    "indicador_instalar": "si",   # si: si faltan paquetes para dibujarlo (gtk3, gtk-layer-shell…), los instala solo con el gestor de paquetes (repositorios oficiales)
    "indicador_juegos": "no",     # si: también se dibuja con un juego en primer plano (por defecto no, para no molestar jugando)
    "parecido": "0.78",           # lo parecido que tiene que sonar el nombre (0-1). Más bajo = acepta más variantes (y más falsos avisos)
    "detector_voz": "volumen",    # V6: cómo se cortan las frases: volumen (de siempre) o silero (detector de voz humana, en la CPU)
    "bajar_al_oir_voz": "no",     # V6: si suena algo y se oye una voz, bajar el sonido enseguida (y subirlo si no era para Lina). Con cualquier detector_voz
    "pista_temprana": "no",       # V6: si una frase dura más de 1,5 s, mirar antes si empieza con el nombre, para pitar sin esperar al final
    "bajada_provisional": "35",   # V6: al oír una voz, a qué % baja lo que suena hasta saber si era para Lina (al oír el nombre, al volumen_al_escuchar)
    "bajada_voz_minima": "0",     # V6: altura mínima de la voz para bajar (0 = el 40 % de la tuya, medida con  lina manos-libres nivel)
    "filtrar_alucinaciones": "si",  # V6: no tomar por orden lo que Whisper inventa (poca confianza, eco de su pista, sin voz humana)
    "pista_ligera": "no",         # V6: la pista de Whisper del manos libres, solo con el nombre (sin vocabulario ni frases de reinicio)
}

# palabras que Whisper se inventa con ruido o silencio
_RUIDOS = ("amara.org", "subtitulos", "suscribete", "gracias por ver")
_SUELTAS = {"gracias", "muchas gracias", "vale", "ok", "eh", "mm", "hm", "ah", "si", "no", "adios"}
_RELLENO = {"pues", "bueno", "venga", "a", "ver", "entonces", "y", "oye"}
_FUNCION = {"a", "de", "la", "el", "en", "y", "que", "los", "las", "un", "una", "con", "por", "para", "se", "lo", "me", "te", "mi", "tu", "su"}


# ----------------------------------------------------------------------------------------------------------------------
# Configuración
# ----------------------------------------------------------------------------------------------------------------------
class Config:
    """Los ajustes del manos libres y del indicador, con los nombres de siempre (nombre, activo, indicador_color…).
    Sin ruta: se leen y se guardan en config.toml (ver ajustes.py). Con ruta: un archivo suelto «clave = valor» (para pruebas y uso antiguo)."""

    def __init__(self, ruta=None, ajustes=None):
        self.ruta: Any = Path(ruta) if ruta else None    # sin ruta, manda AJ (self.ajustes)
        self.ajustes = None if ruta else (ajustes or AJ.actuales(log=lambda m: None))
        self.valores = dict(PREDETERMINADOS)
        self.mtime = None
        self.cargar()

    def cargar(self):
        if self.ajustes is not None:
            self.ajustes.cargar()
            self.valores = dict(PREDETERMINADOS)
            self.valores.update({k: v for k, v in self.ajustes.planas().items() if k in PREDETERMINADOS})
            self.mtime = self.ajustes.marca
            return
        self.valores = dict(PREDETERMINADOS)
        try:
            self.mtime = self.ruta.stat().st_mtime_ns
            texto = self.ruta.read_text(encoding="utf-8")
        except OSError:
            self.mtime = None
            return
        for linea in texto.splitlines():
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, _, valor = linea.partition("=")
            valor = re.split(r"\s+#", valor, maxsplit=1)[0].strip()
            clave = clave.strip().lower()
            if clave in PREDETERMINADOS:
                self.valores[clave] = valor

    def recargar_si_cambio(self):
        try:
            m = self.ajustes._marca() if self.ajustes is not None else self.ruta.stat().st_mtime_ns
        except OSError:
            m = None
        if m != self.mtime:
            self.cargar()
            return True
        return False

    def guardar(self, clave, valor):
        """Cambia un ajuste conservando los comentarios del archivo (y lo crea si no existe)."""
        if self.ajustes is not None:
            seccion, k = AJ.PLANAS[clave]
            try:
                self.ajustes.establecer(seccion, k, valor)
            except ValueError:
                return
            self.valores[clave] = AJ.a_texto_plano(self.ajustes.get(seccion, k))
            self.mtime = self.ajustes.marca
            return
        self.valores[clave] = str(valor)
        try:
            lineas = self.ruta.read_text(encoding="utf-8").splitlines()
        except OSError:
            lineas = [f"{k} = {v}" for k, v in PREDETERMINADOS.items()]
        hecho = False
        for i, l in enumerate(lineas):
            if re.match(rf"\s*{re.escape(clave)}\s*=", l):
                comentario = re.search(r"\s+#.*$", l)
                lineas[i] = f"{clave} = {valor}" + (comentario.group(0) if comentario else "")
                hecho = True
                break
        if not hecho:
            lineas.append(f"{clave} = {valor}")
        self.ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
        try:
            self.mtime = self.ruta.stat().st_mtime_ns
        except OSError:
            pass

    def si(self, clave):
        return self.valores.get(clave, "").strip().lower() in ("si", "sí", "yes", "true", "1", "on")

    def numero(self, clave):
        try:
            return float(str(self.valores.get(clave, PREDETERMINADOS[clave])).replace(",", "."))
        except ValueError:
            return float(PREDETERMINADOS[clave])

    def lista(self, clave):
        return [x.strip() for x in str(self.valores.get(clave, "")).split(",") if x.strip()]

    @property
    def nombres(self):
        return [self.valores["nombre"].strip()] + self.lista("alias")

    @property
    def nombre(self):
        return self.valores["nombre"].strip()


# ----------------------------------------------------------------------------------------------------------------------
# Entender la palabra de activación
# ----------------------------------------------------------------------------------------------------------------------
def opciones_whisper(nombre, pista, maximo, ligera=False, reinicio=""):
    """Las opciones de Whisper para oír si te dirigen la palabra: rápido (sin búsqueda en haz) y con el nombre como pista. Las usan el manos libres de
    verdad (asistente.transcribir_activacion) y el banco `lina probar-voz oye`, para que el banco mida lo mismo que oye Lina. `reinicio` (V6): las
    frases de reinicio que lleva `pista` (las de `comandos.prompt_reinicio`), que aquí se quitan: con música o ruido es lo que Whisper repetía cuando
    no entendía, también detrás del nombre, donde se tomaba por orden y borraba la conversación. `ligera` (V6): solo el nombre, sin el vocabulario."""
    from lina.nucleo import idioma as IDI
    nombre = str(nombre or "lina").capitalize()
    base = f"Oye {nombre}. Escucha {nombre}."
    pista = sin_frases(pista, reinicio)
    return {"language": IDI.actual(), "vad_filter": True, "beam_size": 1, "initial_prompt": (f"{base} {pista}" if pista and not ligera else base)[:maximo]}


def sin_frases(pista, frases):
    """La pista sin las frases de `frases` («Nueva conversación. Olvida lo anterior.», como las pone `prompt_reinicio`), estén donde estén."""
    pista = str(pista or "")
    for frase in re.split(r"(?<=[.!?])\s+", str(frases or "").strip()):
        if frase:
            pista = pista.replace(frase, " ")
    return re.sub(r"\s{2,}", " ", pista).strip()


# ---------------------------------------------------------------- V6: lo que Whisper inventa
NO_VOZ_WHISPER = 0.6              # Whisper cree que no hay voz…
CONFIANZA_MINIMA = -1.0           # …y el texto le sale con poca confianza (su propio criterio contra lo inventado)
REPETICION_MAXIMA = 2.4           # texto muy repetitivo (se comprime demasiado): otra señal de invento
VOZ_REAL_S = 0.3                  # en la espera de la orden y en el seguimiento, voz humana mínima en el trozo


def poco_fiable(segmento):
    """¿Este trozo de Whisper es probablemente inventado? Por lo que el propio Whisper dice de él, no por lo que pone."""
    nsp = float(getattr(segmento, "no_speech_prob", 0.0) or 0.0)
    lp = float(getattr(segmento, "avg_logprob", 0.0) or 0.0)
    cr = float(getattr(segmento, "compression_ratio", 0.0) or 0.0)
    return (nsp > NO_VOZ_WHISPER and lp < CONFIANZA_MINIMA) or cr > REPETICION_MAXIMA


def texto_de_segmentos(segmentos, filtrar=True, al_descartar=None):
    """El texto de los segmentos de Whisper, sin los poco fiables si `filtrar` (y avisando de cada uno a `al_descartar`)."""
    partes = []
    for s in segmentos:
        if filtrar and poco_fiable(s):
            if al_descartar:
                al_descartar("confianza")
            continue
        partes.append(s.text)
    return " ".join(partes).strip()


def es_eco_de_pista(texto, pista):
    """¿Lo transcrito es un trozo de la pista que se le dio a Whisper? (Cuando oye poco o nada, Whisper tiende a repetirla.) Se compara con la pista,
    no con una lista: es eco si es una de sus frases o elementos entera, o un tramo seguido de ella de dos palabras o más."""
    t = " ".join(re.findall(r"[a-zñ0-9]+", normalizar(texto)))
    p = normalizar(pista or "")
    if not t or not p:
        return False
    elementos = {" ".join(re.findall(r"[a-zñ0-9]+", x)) for x in re.split(r"[.,;:¿?¡!]", p)}
    if t in elementos:
        return True
    return len(t.split()) >= 2 and f" {t} " in f" {' '.join(re.findall(r'[a-zñ0-9]+', p))} "


def normalizar(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn" or c == "̃")   # sin tildes (la ñ se conserva hasta la fonética)
    return unicodedata.normalize("NFC", s)


def fonetica(s):
    """Como suena: sin tildes ni mayúsculas, y juntando letras que en español suenan igual (b/v, c/z/s, ll/y, h muda…)."""
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn" or c == "̃")
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"[^a-zñ0-9]", "", s)
    s = s.replace("ñ", "ni").replace("qu", "k").replace("ll", "y").replace("ch", "x")
    s = re.sub(r"c(?=[ei])", "s", s)
    s = s.replace("c", "k").replace("z", "s").replace("v", "b").replace("w", "u").replace("h", "")
    s = re.sub(r"g(?=[ei])", "j", s)
    s = re.sub(r"(.)\1+", r"\1", s)
    return s


def _parecido(a, b):
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _tokens(texto):
    return [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[0-9a-záéíóúüñÁÉÍÓÚÜÑ]+", texto, re.I)]


def _umbral_nombre(fon_nombre, umbral):
    return max(umbral, 0.88) if len(fon_nombre) <= 4 else umbral


def _coincide_nombre(toks, i, nombre, umbral):
    """¿A partir del token i suena el nombre? Devuelve cuántos tokens ocupa (0 si no). Admite el nombre partido: «at las»."""
    fn = fonetica(nombre)
    if not fn:
        return 0
    palabras = len(nombre.split())
    limite = _umbral_nombre(fn, umbral)
    for n in sorted({palabras, palabras + 1, max(1, palabras - 1)}, key=lambda k: (k != palabras, k)):
        grupo = toks[i:i + n]
        if len(grupo) < n:
            continue
        if n > 1 and palabras == 1 and normalizar(grupo[0][0]) in _FUNCION:
            continue                                   # «a las» no es «lina»
        junto = fonetica("".join(t[0] for t in grupo))
        if _parecido(junto, fn) >= limite:
            return n
    return 0


def _es_prefijo(token, prefijos):
    f = fonetica(token)
    if not f:
        return False
    return any(_parecido(f, fonetica(p)) >= 0.74 for p in prefijos)


def buscar_activacion(texto, cfg):
    """(¿te han llamado?, lo que viene después). Solo vale al PRINCIPIO de la frase: «oye lina, …», «escucha lina …», «lina, …».
    Si en medio de una frase aparece «lina» (hablando de otra cosa) no se activa."""
    toks = _tokens(texto)
    if not toks:
        return False, ""
    umbral = cfg.numero("parecido")
    prefijos = cfg.lista("prefijos")
    for i in range(min(len(toks), 4)):
        previos = toks[:i]
        if previos and not all(_es_prefijo(t[0], prefijos) or normalizar(t[0]) in _RELLENO for t in previos):
            break                                       # delante hay otras palabras: no te hablaba a ti
        for nombre in cfg.nombres:
            n = _coincide_nombre(toks, i, nombre, umbral)
            pegado = False
            if not n:                                   # «oylina» pegado en una sola palabra
                f, fnom = fonetica(toks[i][0]), fonetica(nombre)
                for p in prefijos:
                    fp = fonetica(p)
                    if len(f) > len(fp) + 2 and f.startswith(fp) and _parecido(f[len(fp):], fnom) >= max(umbral, 0.85):
                        n, pegado = 1, True
                        break
            if not n:
                continue
            tiene_prefijo = pegado or any(_es_prefijo(t[0], prefijos) for t in previos)
            if tiene_prefijo or cfg.si("sin_prefijo"):
                return True, limpiar_orden(texto[toks[i + n - 1][2]:])
    return False, ""


def limpiar_orden(resto):
    resto = resto.strip(" \t\n,.;:¡!¿?-–—…\"'«»")
    if normalizar(resto) in _SUELTAS or any(r in normalizar(resto) for r in _RUIDOS):
        return ""
    return resto


def es_ruido(texto):
    n = normalizar(texto)
    if re.sub(r"[^a-z ]", "", n).strip() in ("musica", "aplausos", "risas"):
        return True                                       # lo que Whisper escribe cuando oye solo ruido: «[Música]»
    return any(r in n for r in _RUIDOS)


# ----------------------------------------------------------------------------------------------------------------------
# Órdenes por voz sobre el propio manos libres (las entiende el código, sin gastar una llamada a la IA)
# ----------------------------------------------------------------------------------------------------------------------
_TEMA = re.compile(r"\b(manos libres|escucha continua|activacion por voz|palabra de activacion|modo escucha)\b")
_NO_NOMBRE = {"ahora", "de", "la", "el", "un", "una", "que", "asi", "otra", "otro", "nuevo", "mismo", "tu", "tus", "mi", "mis", "por",
              "siempre", "como", "cuando", "cual", "quien", "te", "me", "se", "lo", "a"}


_TEMA_EN = re.compile(r"\b(hands ?free|continuous listening|voice activation|wake word|listening mode)\b")
_NO_NOMBRE_EN = {"now", "the", "a", "an", "that", "so", "like", "as", "my", "your", "always", "when", "which", "who", "you", "me", "it", "to", "be",
                 "called", "just", "really", "going"}


def entender_orden(texto):
    """Devuelve None o una tupla: ('activar',) ('desactivar',) ('juegos', True/False) ('nombre', X) ('pregunta_nombre',) ('estado',).
    Las frases dependen del idioma de Lina."""
    if IDI.actual() == "en":
        return _entender_orden_en(texto)
    return _entender_orden_es(texto)


def _entender_orden_en(texto):
    n = normalizar(texto)
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    if re.search(r"\b(what s your name|what is your name|what do i call you|what should i call you|what is your wake word|how do i wake you|how do i activate you|"
                 r"how do i call you)\b", n):
        return ("pregunta_nombre",)
    m = re.search(r"\b(?:your name is|your name will be|your name should be|change your name to|rename yourself to|call yourself|from now on you are called|"
                  r"from now on your name is|i want you to be called|i will call you|i ll call you|you are called|your wake word is|your wake word will be)\s+"
                  r"([a-z0-9]+(?: [a-z0-9]+)?)", n)
    if m:
        palabras = [p for p in m.group(1).split() if p]
        while palabras and palabras[0] in _NO_NOMBRE_EN:
            palabras.pop(0)
        if palabras and len(palabras[0]) >= 3:
            return ("nombre", palabras[0])
        return ("nombre", "")
    if re.search(r"\b(echo cancell?ation|echo canceller|echo cancel|echo)\b", n):
        if re.search(r"\b(disable|turn off|switch off|remove|without|deactivate|stop)\b", n):
            return ("eco", False)
        if re.search(r"\b(enable|turn on|switch on|activate|install|set up|add)\b", n):
            return ("eco", True)
    if _TEMA_EN.search(n):
        if re.search(r"\b(game|games|gaming|playing|play)\b", n):
            if re.search(r"\b(disable|turn off|switch off|stop|don t|do not|not)\b", n):
                return ("juegos", False)
            if re.search(r"\b(enable|turn on|switch on|keep|leave|want|also)\b", n):
                return ("juegos", True)
        if re.search(r"\b(disable|turn off|switch off|deactivate|stop|cancel|i don t want|i do not want|without)\b", n):
            return ("desactivar",)
        if re.search(r"\b(enable|turn on|switch on|activate|resume|start|i want)\b", n):
            return ("activar",)
        if re.search(r"\b(is|are|working|active|enabled|status|on)\b", n):
            return ("estado",)
    return None


def _entender_orden_es(texto):
    n = normalizar(texto)
    n = re.sub(r"[^a-z0-9ñ ]", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    if re.search(r"\b(como te llamas|como te tengo que llamar|como te llamo|cual es tu nombre|cual es tu palabra de activacion|"
                 r"como te activo|como te despierto)\b", n):
        return ("pregunta_nombre",)
    m = re.search(r"\b(?:te llamas|te llames|llamate|a partir de ahora te llamas|cambia(?:r)? (?:tu|el) nombre (?:a|por)|"
                  r"tu nombre (?:es|sera|va a ser)|quiero que te llames|(?:tu )?palabra de activacion (?:es|sera))\s+(?:ahora\s+)?(?:se\s+)?(?:es\s+)?([a-z0-9ñ]+(?: [a-z0-9ñ]+)?)", n)
    if m:
        palabras = [p for p in m.group(1).split() if p]
        while palabras and palabras[0] in _NO_NOMBRE:
            palabras.pop(0)
        if palabras:
            nombre = palabras[0]
            if len(nombre) >= 3:
                return ("nombre", nombre)
        return ("nombre", "")
    if re.search(r"\b(eco|cancelacion de eco|cancelador de eco)\b", n):
        if re.search(r"\b(desactiva|desactivar|apaga|apagar|quita|quitar|deshabilita|sin)\b", n):
            return ("eco", False)
        if re.search(r"\b(activa|activar|enciende|encender|pon|poner|habilita|instala|instalar)\b", n):
            return ("eco", True)
    if _TEMA.search(n):
        if re.search(r"\b(juego|juegos|jugando|jugar)\b", n):
            if re.search(r"\b(desactiva|apaga|quita|deshabilita|no )", n):
                return ("juegos", False)
            if re.search(r"\b(activa|enciende|pon|habilita|deja|quiero)", n):
                return ("juegos", True)
        if re.search(r"\b(desactiva|desactivar|apaga|apagar|quita|quitar|deshabilita|para|parar|cancela|no quiero|sin)\b", n):
            return ("desactivar",)
        if re.search(r"\b(activa|activar|enciende|encender|pon|poner|habilita|vuelve|quiero)\b", n):
            return ("activar",)
        if re.search(r"\b(esta|estas|funciona|activado|activo|estado)\b", n):
            return ("estado",)
    return None


# ----------------------------------------------------------------------------------------------------------------------
# Que no se escuche a sí mismo: cancelación de eco de PipeWire (resta lo que suena por los altavoces al micrófono)
# ----------------------------------------------------------------------------------------------------------------------
FUENTE_ECO = "lina_eco_source"
FICHERO_ECO = Path.home() / ".config/pipewire/pipewire.conf.d/60-lina-eco.conf"
CONF_ECO = """# Creado por el asistente (lina manos-libres eco). Para quitarlo: lina manos-libres eco quitar
# Además de quitar el eco, limpia el micrófono: supresión de ruido, filtro de graves (zumbidos) y control automático de volumen.
context.modules = [
  { name = libpipewire-module-echo-cancel
    args = {
      library.name = aec/libspa-aec-webrtc
      aec.args = {
        webrtc.noise_suppression = true
        webrtc.high_pass_filter = true
        webrtc.gain_control = true
        webrtc.extended_filter = true
        webrtc.delay_agnostic = true
      }
      monitor.mode = true
      capture.props = { node.name = "lina_eco_capture" }
      source.props = { node.name = "%s" node.description = "Microfono sin eco (asistente)" }
      playback.props = { node.name = "lina_eco_playback" }
    }
  }
]
""" % FUENTE_ECO


def pactl(*args, tiempo=4):
    try:
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=tiempo)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def fuente_eco_existe(ejecutar=pactl):
    return FUENTE_ECO in ejecutar("list", "short", "sources")


def eco_en_uso(ejecutar=pactl):
    return ejecutar("get-default-source").strip() == FUENTE_ECO


def pc_suena(ejecutar=pactl):
    """¿Hay algo sonando ahora mismo en el ordenador (música, vídeo, partido…)? Mira las apps con sonido activo y sin pausar."""
    texto = ejecutar("list", "sink-inputs")
    for bloque in re.split(r"\n(?=Sink Input #)", texto):
        if "Sink Input #" in bloque and re.search(r"Corked:\s*no", bloque) and not re.search(r"Mute:\s*yes", bloque) \
                and FUENTE_ECO not in bloque and "lina_eco" not in bloque:
            return True
    return False


def usar_fuente_eco(log=print, ejecutar=pactl):
    """Si existe el micrófono sin eco y no es ya el predeterminado, lo pone (lo usan el manos libres y el atajo)."""
    if fuente_eco_existe(ejecutar) and not eco_en_uso(ejecutar):
        ejecutar("set-default-source", FUENTE_ECO)
        log("Manos libres: uso el micrófono con cancelación de eco (no oigo lo que suena por los altavoces)")
    return eco_en_uso(ejecutar)


def _reiniciar_audio():
    subprocess.run(["systemctl", "--user", "restart", "pipewire", "pipewire-pulse", "wireplumber"], timeout=30)


MARCA_FALLO = RUT.DATOS / "eco_fallo"      # si instalar el eco falló una vez, no se reintenta solo cada arranque


def configurar_eco(accion="instalar", log=print):
    """Instala o quita la cancelación de eco. Devuelve True si todo quedó como se pedía."""
    if accion == "quitar":
        FICHERO_ECO.unlink(missing_ok=True)
        _reiniciar_audio()
        log("Cancelación de eco quitada: el audio vuelve a ser el de siempre.")
        return True
    if accion == "estado":
        log(f"Micrófono sin eco: {'creado' if fuente_eco_existe() else 'NO existe'} · en uso: {'sí' if eco_en_uso() else 'no'} · sonando ahora en el PC: {'sí' if pc_suena() else 'no'}")
        return True
    FICHERO_ECO.parent.mkdir(parents=True, exist_ok=True)
    FICHERO_ECO.write_text(CONF_ECO)
    log("Cancelación de eco: la preparo (el audio se corta 2-3 segundos)…")
    _reiniciar_audio()
    for _ in range(20):
        time.sleep(1)
        if fuente_eco_existe():
            break
    else:
        FICHERO_ECO.unlink(missing_ok=True)
        _reiniciar_audio()
        log("Cancelación de eco: no se ha podido crear (seguramente falta el módulo webrtc de PipeWire). Dejo el audio como estaba. "
            f"Diagnóstico:  {PL.FAMILIAS.get(PL.familia_actual(), PL._GENERICO)['texto_consultar']} | grep -i webrtc ; find /usr/lib* -path '*spa-0.2/aec*'")
        return False
    MARCA_FALLO.unlink(missing_ok=True)
    usar_fuente_eco(log)
    log("Cancelación de eco: activada. El micrófono resta lo que suena por los altavoces.")
    return True


# ----------------------------------------------------------------------------------------------------------------------
# Cortar el audio en frases
# ----------------------------------------------------------------------------------------------------------------------
class Segmentador:
    """Detector de voz por volumen: junta los bloques de una frase y la entrega cuando hay un silencio."""

    def __init__(self, umbral_min=0.012, silencio_fin=0.8, max_seg=15.0, preroll=0.3, min_voz=0.25):
        self.umbral_min = umbral_min
        self.bloques_silencio = max(1, int(silencio_fin * FRECUENCIA / BLOQUE))
        self.max_bloques = int(max_seg * FRECUENCIA / BLOQUE)
        self.pre: collections.deque = collections.deque(maxlen=max(1, int(preroll * FRECUENCIA / BLOQUE)))
        self.min_voz = max(1, int(min_voz * FRECUENCIA / BLOQUE))
        self.suelo = 0.003
        self.reiniciar()

    def reiniciar(self):
        self.pre.clear()
        self.seg = []
        self.en_voz = False
        self.fuertes = 0
        self.silencio = 0
        self.voz = 0

    @property
    def umbral(self):
        return max(self.umbral_min, self.suelo * 3.0)

    def actual(self):
        """El audio del trozo en curso (vacío si no hay ninguno abierto)."""
        return np.concatenate(self.seg) if self.en_voz and self.seg else np.zeros(0, dtype=np.float32)

    def alimentar(self, bloque):
        """Entrega un bloque. Devuelve la frase completa (array float32) cuando termina, o None."""
        b = np.asarray(bloque, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(b * b))) if len(b) else 0.0
        fuerte = rms >= self.umbral
        if not self.en_voz:
            if not fuerte:
                self.suelo = 0.98 * self.suelo + 0.02 * rms
                self.fuertes = 0
                self.pre.append(b)
                return None
            self.fuertes += 1
            self.pre.append(b)
            if self.fuertes >= 3:
                self.en_voz = True
                self.seg = list(self.pre)
                self.pre.clear()
                self.voz = self.fuertes
                self.silencio = 0
            return None
        self.seg.append(b)
        if rms >= self.umbral * 0.7:
            self.silencio = 0
            self.voz += 1
        else:
            self.silencio += 1
        if self.silencio >= self.bloques_silencio or len(self.seg) >= self.max_bloques:
            audio = np.concatenate(self.seg)
            voz = self.voz
            self.reiniciar()
            return audio if voz >= self.min_voz else None
        return None


BAJADA_TRAS_S = 0.25              # V6: voz seguida que hace falta para bajar el sonido (no se baja por un golpe o un ruido corto)
BAJADA_MIRAR_S = 1.2              # V6: si la voz sigue, a este tiempo Whisper mira si empezaba con el nombre; si no, el sonido vuelve ya
BAJADA_GRACIA_S = 1.5             # V6: si la voz acabó y no hubo nombre en este tiempo, el sonido vuelve (aunque el trozo siga abierto)
PAUSA_FALSA_S = 10.0              # V6: tras una bajada en falso (la voz no era para Lina), tanto sin volver a bajar al oír una voz; cada voz cercana que
#                                   se oiga en la pausa la alarga otro tanto (la charla sigue), así que solo se vuelve a bajar tras ese rato de silencio
PAUSA_FALSA_MAX_S = 60.0          # V6: tope de esa pausa, que se dobla mientras sigan las bajadas en falso (10, 20, 40, 60 s)
PAUSA_FALSA_SEGUIDA_S = 30.0      # V6: una bajada en falso a menos de esto del final de la pausa anterior cuenta como «siguen» (la conversación sigue)
BAJADA_VOZ_RELATIVA = 0.4         # V6: sin bajada_voz_minima, solo se baja con una voz de al menos el 40 % de la altura de la tuya


class DetectorSilero:
    """V6: la probabilidad de que lo que llega sea voz humana, con Silero VAD v6 (el modelo que trae faster-whisper; licencia MIT, en la CPU, un hilo),
    bloque a bloque: guarda su estado y el contexto entre llamadas. Música, ruido y golpes dan poca probabilidad; una voz, mucha."""
    MUESTRAS, CONTEXTO = 512, 64

    def __init__(self, sesion=None):
        if sesion is None:
            import os

            import onnxruntime
            from faster_whisper.utils import get_assets_path
            opciones = onnxruntime.SessionOptions()
            opciones.inter_op_num_threads = opciones.intra_op_num_threads = 1
            opciones.log_severity_level = 4
            sesion = onnxruntime.InferenceSession(os.path.join(get_assets_path(), "silero_vad_v6.onnx"), providers=["CPUExecutionProvider"],
                                                  sess_options=opciones)
        self.sesion = sesion
        self.reiniciar()

    def reiniciar(self):
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.contexto = np.zeros(self.CONTEXTO, dtype=np.float32)
        self.pendiente = np.zeros(0, dtype=np.float32)
        self.ultima = 0.0

    def prob(self, bloque):
        """La probabilidad de voz del último tramo completo de 32 ms (los bloques de 30 ms se van juntando)."""
        self.pendiente = np.concatenate([self.pendiente, np.asarray(bloque, dtype=np.float32).reshape(-1)])
        while len(self.pendiente) >= self.MUESTRAS:
            tramo, self.pendiente = self.pendiente[:self.MUESTRAS], self.pendiente[self.MUESTRAS:]
            entrada = np.concatenate([self.contexto, tramo])[None, :]
            salida, self.h, self.c = self.sesion.run(None, {"input": entrada, "h": self.h, "c": self.c})
            self.ultima = float(np.ravel(salida)[0])
            self.contexto = tramo[-self.CONTEXTO:]
        return self.ultima


class SegmentadorVoz(Segmentador):
    """V6: como el Segmentador, pero lo que abre y cierra un trozo es la voz humana (Silero) y no el volumen: con música o ruido de fondo, el trozo dura
    lo que dura tu frase en vez de llegar a los 15 s. Empieza tras 3 tramos seguidos con probabilidad ≥ 0,5 (con 0,5 s de antes, porque con mucho fondo
    Silero tarda un poco en darla por voz) y acaba tras 0,6 s por debajo de 0,35."""

    def __init__(self, detector, umbral_min=0.012, silencio_fin=0.6, max_seg=15.0, preroll=0.5, min_voz=0.25, prob_voz=0.5, prob_fin=0.35):
        super().__init__(umbral_min, silencio_fin, max_seg, preroll, min_voz)
        self.detector, self.prob_voz, self.prob_fin = detector, prob_voz, prob_fin

    def reiniciar(self):
        super().reiniciar()
        if getattr(self, "detector", None) is not None:
            self.detector.reiniciar()

    def alimentar(self, bloque):
        b = np.asarray(bloque, dtype=np.float32).reshape(-1)
        p = self.detector.prob(b)
        if not self.en_voz:
            self.pre.append(b)
            if p < self.prob_voz:
                self.fuertes = 0
                return None
            self.fuertes += 1
            if self.fuertes >= 3:
                self.en_voz = True
                self.seg = list(self.pre)
                self.pre.clear()
                self.voz = self.fuertes
                self.silencio = 0
            return None
        self.seg.append(b)
        if p >= self.prob_fin:
            self.silencio = 0
            self.voz += 1
        else:
            self.silencio += 1
        if self.silencio >= self.bloques_silencio or len(self.seg) >= self.max_bloques:
            audio = np.concatenate(self.seg)
            voz = self.voz
            self.seg, self.en_voz, self.fuertes, self.silencio, self.voz = [], False, 0, 0, 0
            self.pre.clear()
            return audio if voz >= self.min_voz else None
        return None


def crear_segmentador(cfg, log=print, detector=None):
    """El detector de frases que piden tus ajustes (`activacion.detector_voz`). Si pides silero y no se puede cargar (falta onnxruntime o el modelo),
    el de volumen de siempre, y se dice. → (segmentador, «silero»|«volumen»)."""
    if str(cfg.valores.get("detector_voz", "volumen")).strip().lower() == "silero":
        try:
            return SegmentadorVoz(detector or DetectorSilero(), cfg.numero("sensibilidad")), "silero"
        except Exception as e:
            log(f"Manos libres: no puedo cargar Silero ({type(e).__name__}: {str(e)[:120]}); corto las frases por volumen")
    return Segmentador(cfg.numero("sensibilidad")), "volumen"


def silero_disponible():
    """¿Se puede cargar Silero? (para  lina doctor). → (sí/no, motivo)."""
    try:
        DetectorSilero()
        return True, ""
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:120]}"


# ----------------------------------------------------------------------------------------------------------------------
# El oyente
# ----------------------------------------------------------------------------------------------------------------------
class ManosLibres:
    """Hilo que escucha el micrófono y llama a asistente.atender_manos_libres(texto) cuando te dirijas a él.

    El asistente debe tener: estado, interrumpiendo, modo_privado, atender_manos_libres(texto), en_juego().
    transcribir(audio) → texto. Todo lo demás (pitido, log, reloj) es inyectable para poder probarlo sin micrófono."""

    def __init__(self, asistente, transcribir, log=print, pitido=lambda f: None, reloj=time.time, cfg=None, abrir_micro=None, pactl=pactl):
        self.a = asistente
        self.transcribir = transcribir
        self.log = log
        self.pitido = pitido
        self.reloj = reloj
        self.cfg = cfg or Config()
        self.abrir_micro = abrir_micro
        self.pactl = pactl
        self.eco_activo = False
        self.seg, self.detector = crear_segmentador(self.cfg, log)
        self._provisional = False         # V6: el sonido se bajó al oír una voz, antes de saber si era para Lina
        self._pista_hecha = False         # V6: ya se miró el principio de este trozo
        self._pitado = False              # V6: ya sonó el pitido de este trozo por la pista temprana
        self.pista_en_uso = ""            # V6: la pista que se le acaba de dar a Whisper (para reconocer su eco)
        self.descartes = {}               # V6: lo descartado por inventado: {motivo: veces}
        self.soltadas_pronto = []         # V6: horas en que la comprobación temprana devolvió el volumen
        self._bajada_t = None             # V6: cuándo se bajó el sonido provisionalmente (para la duración de una bajada en falso)
        self._para_lina_t = -1.0          # V6: la última vez que un trozo fue para Lina (el nombre, o un seguimiento atendido)
        self._sin_bajar_hasta = 0.0       # V6: tras una bajada en falso, no se vuelve a bajar hasta aquí
        self._pausa_falsa = 0.0           # V6: la última pausa que se puso (0 = ninguna en curso)
        self._ultima_falsa = None         # V6: cuándo acabó la última pausa (para saber si las bajadas en falso siguen)
        self._juez: Any = None            # V6: el Silero que mira si un trozo lleva voz humana de verdad
        self._oido = None                 # V6: el Silero de la bajada (aparte del que corta las frases): se carga al usarla
        self._oido_roto = False
        self._reiniciar_bajada()
        self._umbral_bajada = self._calcular_umbral_bajada()
        self.cola: queue.Queue = queue.Queue(maxsize=600)
        self.modo = None                  # None | "orden" (ha dicho el nombre y falta la orden)
        self.limite_orden = 0.0
        self.seguimiento_hasta = 0.0
        self.silencio_hasta = 0.0
        self.estado_previo = "esperando"
        self.juego = False
        self.t_juego = 0.0
        self.t_config = 0.0
        self.parado = threading.Event()
        self.reabrir = threading.Event()        # hay que reabrir el micrófono (cambió el audio del sistema)
        self.ultimo_motivo_pausa = None
        self.oye = None                   # V14a: la activación de ahora con algo sonando ({t, bajado, voz}), hasta saber cómo acabó

    # --- hilo ---
    def iniciar(self):
        threading.Thread(target=self._vivir, daemon=True, name="manos-libres").start()

    def _vivir(self):
        while not self.parado.is_set():
            try:
                self._escuchar()
            except Exception as e:
                self.log(f"Manos libres: el micrófono ha fallado ({e!r}); reintento en 30 s")
            if self.reabrir.is_set():
                self.reabrir.clear()
                time.sleep(2)
                continue
            self.parado.wait(30)

    def _escuchar(self):
        import sounddevice as sd
        self._preparar_eco()
        self.log(f"Manos libres: listo. Di «Oye {self.cfg.nombre.capitalize()}» para hablarme sin pulsar nada"
                 + ("" if self.cfg.si("activo") else " (ahora está DESACTIVADO: lina config poner activacion.activo si)"))
        flujo = sd.InputStream(samplerate=FRECUENCIA, channels=1, dtype="float32", blocksize=BLOQUE,
                               callback=lambda datos, *_: self._meter(datos))
        with flujo:
            while not self.parado.is_set() and not self.reabrir.is_set():
                try:
                    bloque = self.cola.get(timeout=0.5)
                except queue.Empty:
                    self.tic()
                    continue
                self.procesar_bloque(bloque)

    def _preparar_eco(self):
        """Por defecto el eco se cancela solo: la primera vez lo instala (con permiso de eco = auto), después solo lo usa."""
        self.eco_activo = False
        if self.cfg.valores.get("eco", "auto").lower() == "no":
            return
        if not fuente_eco_existe(self.pactl):
            if FICHERO_ECO.exists():                       # ya instalado: PipeWire puede estar aún arrancando
                for _ in range(15):
                    if fuente_eco_existe(self.pactl):
                        break
                    time.sleep(1)
            elif not MARCA_FALLO.exists():
                if not configurar_eco("instalar", self.log):
                    try:
                        MARCA_FALLO.parent.mkdir(parents=True, exist_ok=True)
                        MARCA_FALLO.touch()
                    except OSError:
                        pass
        self.eco_activo = usar_fuente_eco(self.log, self.pactl)
        if not self.eco_activo:
            self.log("Manos libres: sin cancelación de eco. Con sonido en el PC oirá también lo que suene")

    def cambiar_eco(self, activar):
        """Orden por voz «activa/desactiva el eco»: lo hace en segundo plano cuando termine de hablar y reabre el micrófono."""
        self.cfg.guardar("eco", "auto" if activar else "no")

        def trabajo():
            for _ in range(60):                            # espera a que acabe de decir la confirmación (cortaría su voz)
                if self.a.estado == "esperando":
                    break
                time.sleep(0.5)
            if activar:
                MARCA_FALLO.unlink(missing_ok=True)
                configurar_eco("instalar", self.log)
            else:
                configurar_eco("quitar", self.log)
            self.reabrir.set()
        threading.Thread(target=trabajo, daemon=True).start()

    def _meter(self, datos):
        try:
            self.cola.put_nowait(datos[:, 0].copy())
        except queue.Full:
            pass                                            # si Whisper va retrasado se descarta lo más viejo en vez de acumular

    def parar(self):
        self.parado.set()

    # --- estado ---
    def pausa(self):
        """Por qué NO hay que escuchar ahora (o None)."""
        a = self.a
        if not self.cfg.si("activo"):
            return "desactivado"
        if getattr(a, "modo_privado", False):
            return "modo privado"
        if a.estado in ("grabando", "hablando") or getattr(a, "interrumpiendo", False):
            return "ocupado"
        if self.reloj() < self.silencio_hasta:
            return "eco"
        if not self.cfg.si("en_juegos") and self.juego:
            return "juego"
        return None

    def tic(self):
        """Cosas periódicas: releer la configuración, mirar si hay un juego en primer plano, caducar esperas."""
        ahora = self.reloj()
        if ahora - self.t_config > 3:
            self.t_config = ahora
            if self.cfg.recargar_si_cambio():
                self.seg.umbral_min = self.cfg.numero("sensibilidad")
                self._umbral_bajada = self._calcular_umbral_bajada()
                pedido = str(self.cfg.valores.get("detector_voz", "volumen")).strip().lower()
                if pedido != self.detector:                     # V6: se cambió el detector de frases: el nuevo, sin reiniciar
                    self._soltar_provisional()
                    self.seg, self.detector = crear_segmentador(self.cfg, self.log)
                self.log(f"Manos libres: configuración recargada (nombre «{self.cfg.nombre}», "
                         f"{'activo' if self.cfg.si('activo') else 'desactivado'})")
        if ahora - self.t_juego > 4 and not self.cfg.si("en_juegos") and self.cfg.si("activo"):
            self.t_juego = ahora
            try:
                nuevo = bool(self.a.en_juego())
            except Exception:
                nuevo = False
            if nuevo != self.juego:
                self.log("Manos libres: " + ("hay un juego en primer plano: dejo de escuchar (usa el atajo)" if nuevo else "ya no hay juego: vuelvo a escuchar"))
            self.juego = nuevo
        if self.modo == "orden" and ahora > self.limite_orden and not self.seg.en_voz:
            self.modo = None
            self.log("Manos libres: no he oído la orden; vuelvo a esperar")
            self._anotar_oye("sin_orden")
            self.pitido(400)
            self.silencio_hasta = self.reloj() + 0.35

    def _pitar_si_no_pitado(self):
        """El pitido de «te he oído», salvo que ya sonara por la pista temprana en este mismo trozo."""
        if not self._pitado:
            self.pitido(1000)
        self._pitado = True

    def _nueva_peticion(self):
        self.log("")
        self.log("=" * 22 + " NUEVA PETICIÓN " + "=" * 22)

    def _seguir_estado(self):
        """Abre la ventana de seguimiento cuando acaba de contestarte."""
        est = self.a.estado
        ahora = self.reloj()
        if self.estado_previo in ("hablando", "pensando") and est == "esperando":
            self.silencio_hasta = ahora + 0.6                # la cola del eco del altavoz
            s = self.cfg.numero("seguimiento")
            # V17: solo si Lina espera tu respuesta (algo pendiente de tu «sí» o te ha hecho una pregunta de verdad, no «no te he entendido»): lo
            # decide el asistente por hechos y una consulta corta (espera_respuesta). Con el atajo no hay ventana de seguimiento
            if s > 0 and getattr(self.a, "origen_voz_libre", True) and getattr(self.a, "espera_respuesta", False):
                self.seguimiento_hasta = ahora + 0.6 + s
        if est != "esperando" and not getattr(self.a, "origen_voz_libre", True):
            self.seguimiento_hasta = 0.0                     # se está atendiendo algo pedido con el atajo: cualquier ventana anterior se cierra
        self.estado_previo = est

    def _sonido_en_espera_de_orden(self):
        """Te ha oído el nombre y espera la orden: baja lo que suena para oírte bien; cuando la orden llega (o se cansa de esperar) lo devuelve."""
        espera = self.modo == "orden"
        if espera == getattr(self, "_sonido_bajado", False):
            return
        self._sonido_bajado = espera
        try:
            if espera:                                   # el pitido de «te he oído» dura 0,12 s: se espera a que acabe para que no se baje con lo demás
                threading.Timer(0.4, self._bajar_tras_pitido).start()
            else:
                self.a._subir_sonido("manos libres")
        except AttributeError:
            pass

    def _bajar_tras_pitido(self):
        if self.modo != "orden":
            return
        self.a._bajar_sonido("manos libres")
        oye = getattr(self, "oye", None)
        if oye is not None and oye["bajado"] is None:
            oye["bajado"] = self.reloj()

    def _suena_algo(self):
        try:
            return pc_suena(self.pactl)
        except Exception:
            return False

    def _anotar_oye(self, forma):
        """V14a: cómo fue una activación con algo sonando, en escuchas.jsonl (solo números): de una frase (todo se oye con el sonido alto), en dos tiempos
        (cuánto tardó en bajar tras el pitido y si empezaste a hablar antes) o sin orden. Decide si hace falta V6 (bajar al oír el nombre)."""
        oye, self.oye = self.oye, None
        if oye is None:
            return
        datos = {"forma": forma}
        if oye["bajado"] is not None:
            datos["bajado_ms"] = (oye["bajado"] - oye["t"]) * 1000
        if forma == "dos_tiempos":
            datos["voz_antes"] = oye["voz"] is not None and (oye["bajado"] is None or oye["voz"] < oye["bajado"])
        anotar = getattr(self.a, "_anotar_escucha", None)
        if anotar:
            anotar("oye_lina", **datos)

    def procesar_bloque(self, bloque):
        """Un bloque de audio (30 ms). Si completa una frase, la trata. Devuelve el texto tratado (solo para pruebas)."""
        self.tic()
        self._seguir_estado()
        self._sonido_en_espera_de_orden()
        motivo = self.pausa()
        if motivo:
            self.seg.reiniciar()
            self._soltar_provisional(falsa=False)            # lo has pausado tú: no se sabe si era para Lina
            self._reiniciar_bajada()
            self._pista_hecha = self._pitado = False
            if motivo != self.ultimo_motivo_pausa and motivo in ("juego", "modo privado"):
                self.log(f"Manos libres en pausa ({motivo})")
            self.ultimo_motivo_pausa = motivo
            return None
        self.ultimo_motivo_pausa = None
        self._vigilar_voz(bloque)
        frase = self.seg.alimentar(bloque)
        if self.oye is not None and self.oye["voz"] is None and self.modo == "orden" and self.seg.en_voz:
            self.oye["voz"] = self.reloj()            # el detector la nota un poco después de que empieces: si acaso, cuenta de menos
        if frase is None:
            if self.seg.en_voz:
                self._pista_temprana()
            else:
                self._soltar_provisional()                # el trozo se descartó (demasiado corto): si se bajó el sonido, vuelve
                self._pista_hecha = self._pitado = False
            return None
        texto = self.tratar_frase(frase)
        self._pista_hecha = self._pitado = False
        self._soltar_provisional()
        return texto

    # --- V6: avisar antes ---
    def _reiniciar_bajada(self):
        self._racha = self._fuertes = self._sin_voz = 0
        self._desde_voz = []              # los bloques desde que empezó esta voz (con un poco de antes), para mirar su principio
        self._antes_voz: collections.deque = collections.deque(maxlen=10)
        self._soltada = False             # ya se miró y no era el nombre: no se vuelve a bajar hasta que esta voz acabe
        self._mirado = False
        self._fin_voz_t = None

    def _calcular_umbral_bajada(self):
        """La altura mínima de una voz para bajar el sonido: `bajada_voz_minima`, o el 40 % de la tuya (lo último que midió  lina manos-libres
        nivel), o, sin medida, 3 veces tu sensibilidad. Una voz lejana o de la tele llega más baja que la tuya."""
        fijo = self.cfg.numero("bajada_voz_minima")
        if fijo > 0:
            return fijo
        medido = leer_nivel()
        if medido:
            return BAJADA_VOZ_RELATIVA * float(medido["voz"])
        return 3.0 * self.cfg.numero("sensibilidad")

    def _bajar(self, nivel=None):
        try:
            if nivel is None:
                self.a._bajar_sonido("manos libres")
            else:
                try:
                    self.a._bajar_sonido("manos libres", nivel=nivel)
                except TypeError:                          # quien no sabe de niveles: baja al de siempre
                    self.a._bajar_sonido("manos libres")
        except AttributeError:
            pass

    def _subir(self):
        try:
            self.a._subir_sonido("manos libres")
        except AttributeError:
            pass

    def _vigilar_voz(self, bloque):
        """V6, con `bajar_al_oir_voz`: un Silero propio (corte las frases quien las corte) mira cada bloque. Si suena algo y oyes una voz cercana durante
        BAJADA_TRAS_S, el sonido baja al nivel provisional (`bajada_provisional`); al oír el nombre baja del todo (al volumen_al_escuchar); si a
        BAJADA_MIRAR_S Whisper ve que esa voz no empezaba con el nombre, o la voz acaba y no hay nombre en BAJADA_GRACIA_S, vuelve como estaba."""
        if not self.cfg.si("bajar_al_oir_voz") or self._oido_roto or pausa_activa() is not None:
            return
        if self._oido is None:
            try:
                self._oido = DetectorSilero()
            except Exception as e:
                self._oido_roto = True
                self.log(f"Manos libres: no puedo cargar Silero para bajar el sonido al oír una voz ({type(e).__name__}); no lo bajo")
                return
        b = np.asarray(bloque, dtype=np.float32).reshape(-1)
        p = self._oido.prob(b)
        if p >= 0.5:
            if not self._racha:
                self._desde_voz = list(self._antes_voz)
            self._racha += 1
            self._sin_voz = 0
            self._fin_voz_t = None
            if float(np.sqrt(np.mean(b * b))) >= self._umbral_bajada:
                self._fuertes += 1
        elif self._racha:
            self._sin_voz += 1
            if self._sin_voz * BLOQUE / FRECUENCIA >= 0.6:            # esta voz ha acabado
                self._racha = self._fuertes = self._sin_voz = 0
                self._desde_voz, self._soltada, self._mirado = [], False, False
                if self._provisional and self.modo != "orden" and not self._pitado:
                    self._fin_voz_t = self.reloj()
        self._antes_voz.append(b)
        if self._racha:
            self._desde_voz.append(b)
        tras = int(round(BAJADA_TRAS_S * FRECUENCIA / BLOQUE))
        bajaria = (not self._provisional and not self._soltada and self._racha >= tras and self._fuertes >= 3 and self.modo != "orden"
                   and not getattr(self, "_sonido_bajado", False))
        if bajaria and self.reloj() < self._sin_bajar_hasta:
            self._sin_bajar_hasta = self._ultima_falsa = max(self._sin_bajar_hasta, self.reloj() + self._pausa_falsa)   # la charla sigue: la pausa también
        elif bajaria and self._suena_algo():
            self._provisional = True
            self._bajada_t = self.reloj()
            self._bajar(int(self.cfg.numero("bajada_provisional")))
        if self._provisional and not self._mirado and not self._pitado and self.modo != "orden" and self._racha and not self._sin_voz:
            if len(self._desde_voz) * BLOQUE >= (BAJADA_MIRAR_S + 0.3) * FRECUENCIA:     # 1,2 s de voz (y 0,3 s de antes)
                self._mirado = True
                try:
                    texto = (self.transcribir(np.concatenate(self._desde_voz)) or "").strip()
                except Exception:
                    texto = ""
                nombre = bool(texto and not es_ruido(texto) and buscar_activacion(texto, self.cfg)[0])
                if not nombre and self.cfg.si("filtrar_alucinaciones") and texto and es_eco_de_pista(texto, self.pista_en_uso):
                    self._descartar("eco")                   # Whisper ha repetido su pista: no se sabe si era el nombre; sigue bajo hasta el final
                elif not nombre:
                    self._provisional, self._soltada = False, True
                    self.soltadas_pronto.append(self.reloj())
                    self._subir()
                    self._bajada_en_falso()
        if self._provisional and self._fin_voz_t is not None and self.reloj() - self._fin_voz_t > BAJADA_GRACIA_S and self.modo != "orden":
            self._provisional, self._fin_voz_t = False, None
            self._subir()
            self._bajada_en_falso()

    def _bajada_en_falso(self):
        """V6: el sonido se bajó al oír una voz y no era para Lina (un hecho: ni el nombre ni un seguimiento atendido desde que bajó). Se apunta (la hora
        y cuánto duró, nada de lo dicho) y no se vuelve a bajar en PAUSA_FALSA_S, contados desde la última voz cercana (cada una que se oiga en la pausa la alarga); si siguen (la
        siguiente llega antes de PAUSA_FALSA_SEGUIDA_S tras acabar la pausa anterior), la pausa se dobla hasta PAUSA_FALSA_MAX_S. En una conversación
        seguida, baja solo la primera vez."""
        ahora = self.reloj()
        if self._bajada_t is None or self._para_lina_t >= self._bajada_t:
            self._bajada_t = None
            return
        duracion, self._bajada_t = ahora - self._bajada_t, None
        sigue = self._ultima_falsa is not None and self._pausa_falsa and ahora - self._ultima_falsa <= PAUSA_FALSA_SEGUIDA_S
        self._pausa_falsa = min(self._pausa_falsa * 2, PAUSA_FALSA_MAX_S) if sigue else PAUSA_FALSA_S
        self._sin_bajar_hasta = ahora + self._pausa_falsa
        self._ultima_falsa = self._sin_bajar_hasta
        anotar = getattr(self.a, "_anotar_escucha", None)
        if anotar:
            try:
                anotar("bajada_en_falso", hora=time.strftime("%H:%M"), bajada_ms=duracion * 1000, pausa=self._pausa_falsa)
            except Exception as e:
                self.log(f"Manos libres: no he podido apuntar la bajada en falso ({type(e).__name__})")

    def _para_lina(self):
        """V6: este trozo era para Lina: la bajada no fue en falso, y la pausa tras las bajadas en falso se acaba (vuelve a empezar por PAUSA_FALSA_S)."""
        self._para_lina_t = self.reloj()
        self.olvidar_pausa_falsa()

    def olvidar_pausa_falsa(self):
        """V6: sin pausa tras bajadas en falso: la próxima voz cercana vuelve a bajar el sonido, y una bajada en falso vuelve a empezar por
        PAUSA_FALSA_S. También lo usa el banco en vivo, para que cada frase del guion se mida como si fuera la primera."""
        self._sin_bajar_hasta, self._pausa_falsa, self._ultima_falsa = 0.0, 0.0, None

    def _descartar(self, motivo):
        """V6: algo que Whisper ha devuelto no se toma por orden (lo ha inventado): se cuenta y queda en el registro, sin el texto."""
        self.descartes[motivo] = self.descartes.get(motivo, 0) + 1
        self.log(f"Manos libres: no lo tomo por orden ({motivo})")

    def _voz_real(self, audio):
        """V6: segundos de voz humana (Silero) que hay en el trozo. None si Silero no se puede cargar (entonces no se mira, como antes)."""
        if self._juez is None:
            try:
                self._juez = DetectorSilero()
            except Exception as e:
                self._juez = False
                self.log(f"Manos libres: no puedo cargar Silero para mirar si hay voz de verdad ({type(e).__name__}); no lo miro")
        if not self._juez:
            return None
        self._juez.reiniciar()
        try:
            audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        except (TypeError, ValueError):
            return None                                     # no es audio que se pueda mirar: no se juzga
        voz = 0
        for i in range(0, len(audio) - BLOQUE + 1, BLOQUE):
            if self._juez.prob(audio[i:i + BLOQUE]) >= 0.5:
                voz += 1
        return voz * BLOQUE / FRECUENCIA

    def _inventado(self, texto, audio):
        """V6, con `filtrar_alucinaciones`: donde no hace falta el nombre (la espera de la orden y el seguimiento), ¿es esto algo que no has dicho? Eco
        de la pista de Whisper, o un trozo sin voz humana de verdad."""
        if not self.cfg.si("filtrar_alucinaciones"):
            return False
        if es_eco_de_pista(texto, self.pista_en_uso):
            self._descartar("eco")
            return True
        voz = self._voz_real(audio)
        if voz is not None and voz < VOZ_REAL_S:
            self._descartar("sin_voz")
            return True
        return False

    def _soltar_provisional(self, falsa=True):
        """La bajada provisional, al terminar el trozo: si te oyó el nombre y espera la orden, baja del todo (al volumen_al_escuchar) y sigue así (lo
        sube la espera de la orden al acabar); si no, vuelve como estaba (y, si no era para Lina, cuenta como bajada en falso)."""
        if not self._provisional:
            return
        self._provisional = False
        if self.modo == "orden":
            self._bajada_t = None
            self._bajar()
            self._sonido_bajado = True
            return
        self._subir()
        if falsa:
            self._bajada_en_falso()
        self._bajada_t = None

    def _pista_temprana(self):
        """Con `pista_temprana`: si el trozo pasa de 1,5 s, Whisper mira su principio en cuanto lo tiene; si empieza con el nombre, pita ya (y baja el
        sonido), sin esperar al final. La orden se saca del trozo entero, como siempre."""
        if self._pista_hecha or self.modo == "orden" or not self.cfg.si("pista_temprana"):
            return
        actual = self.seg.actual()
        if len(actual) < int(1.5 * FRECUENCIA):
            return
        self._pista_hecha = True
        try:
            texto = (self.transcribir(actual[:int(1.5 * FRECUENCIA)]) or "").strip()
        except Exception:
            return
        if texto and not es_ruido(texto) and buscar_activacion(texto, self.cfg)[0]:
            self._para_lina()
            self.log("Manos libres: te he oído el nombre al principio de la frase; aviso ya")
            self.pitido(1000)
            self._pitado = True
            if self._provisional:
                self._bajar()                                # ya era el nombre: del provisional al de siempre
            elif self._suena_algo():
                self._provisional = True
                self._bajar()

    def _atender(self, orden, via):
        """V17: le pasa la orden al asistente diciéndole cómo llegó: «nombre» (tras «Oye Lina» y el pitido), «nombre_y_orden» (todo en la misma frase) o
        «seguimiento» (sin decir el nombre). Con las dos últimas, el asistente pregunta antes a la IA si de verdad se dirige a Lina."""
        self.a.via_manos_libres = via
        return self.a.atender_manos_libres(orden)

    # --- lo que se hace con cada frase ---
    def tratar_frase(self, audio):
        ahora = self.reloj()
        try:
            texto = (self.transcribir(audio) or "").strip()
        except Exception as e:
            self.log(f"Manos libres: error al transcribir ({e!r})")
            return None
        if not texto or es_ruido(texto):
            return None
        ahora = self.reloj()
        activada, orden = buscar_activacion(texto, self.cfg)
        if pausa_activa() is not None:
            # V17: en pausa no se hace caso a nada. El nombre solo la quita si viene con una orden y la IA ve que va para Lina (lo decide el asistente);
            # un «Oye Lina» suelto, o una conversación que la nombra, no la quita
            if not activada or not orden:
                return None
            self._para_lina()
            self._nueva_peticion()
            self.log(f"Manos libres: me has nombrado durante la pausa con «{orden}»; pregunto si va para mí")
            self._atender(orden, "en_pausa")
            return texto
        if activada:
            self._para_lina()
            self.modo = None
            self.seguimiento_hasta = 0.0
            self._nueva_peticion()
            self.oye = {"t": self.reloj(), "bajado": None, "voz": None} if self._suena_algo() else None
            if orden:
                self.log(f"Manos libres: me has llamado y has dicho «{orden}» (oído: «{texto}»)")
                self._pitar_si_no_pitado()
                self.silencio_hasta = self.reloj() + 0.35
                self._anotar_oye("una_frase")
                self._atender(orden, "nombre_y_orden")
            else:
                self.log(f"Manos libres: me has llamado (oído: «{texto}»); espero tu orden")
                self._pitar_si_no_pitado()
                self.modo = "orden"
                self.limite_orden = self.reloj() + 0.35 + self.cfg.numero("espera_orden")
                self.silencio_hasta = self.reloj() + 0.35
            return texto
        if self.modo == "orden":
            if self._inventado(texto, audio):
                return None                                  # no lo has dicho tú: se sigue esperando la orden
            self.modo = None
            orden = limpiar_orden(texto)
            self._anotar_oye("dos_tiempos" if orden else "sin_orden")
            if orden:
                self.log(f"Manos libres: orden «{orden}»")
                self._atender(orden, "nombre")            # tras el pitido: va para Lina, sin la consulta «¿va para mí?»
            return texto
        if ahora <= self.seguimiento_hasta and self.a.estado == "esperando" and (self.eco_activo or not pc_suena(self.pactl)):
            if self._inventado(texto, audio):
                return None                                  # no lo has dicho tú: la ventana de seguimiento sigue abierta
            self.seguimiento_hasta = 0.0                      # una sola frase de seguimiento por respuesta
            orden = limpiar_orden(texto)
            if len(orden.split()) >= 2:
                self._para_lina()
                self._nueva_peticion()
                self.log(f"Manos libres: seguimiento sin nombre «{orden}»")
                self._atender(orden, "seguimiento")
            return texto
        if self.cfg.si("registro_ruido"):
            self.log(f"Manos libres: oído pero no va para mí (se tira): «{texto[:40]}{'…' if len(texto) > 40 else ''}»")
        return None


# ----------------------------------------------------------------------------------------------------------------------
# Pausa (V17, 2026-12-13): «no me escuches un rato», entendido por la IA (herramienta pausar_manos_libres) o con  lina manos-libres pausa [MIN]
# ----------------------------------------------------------------------------------------------------------------------
ARCHIVO_PAUSA = RUT.ESTADO / "manos_libres_pausa.json"   # {"hasta": segundos de época}: lo escriben la herramienta y el comando, lo lee el manos libres
PAUSA_MINUTOS = 30
PAUSA_MAX_MINUTOS = 24 * 60


def pausar(minutos=None, archivo=None, ahora=None):
    """Deja de reaccionar al manos libres durante `minutos` (30 si no se dice; de 1 a 24 h). Mientras dura no hace caso a nada; su nombre con una orden
    para ella (lo entiende la IA) la quita, y un nombre suelto no. Devuelve los minutos que dura."""
    import json
    archivo = Path(archivo or ARCHIVO_PAUSA)
    try:
        minutos = int(round(float(minutos))) if minutos not in (None, "") else PAUSA_MINUTOS
    except (TypeError, ValueError):
        minutos = PAUSA_MINUTOS
    minutos = max(1, min(PAUSA_MAX_MINUTOS, minutos if minutos > 0 else PAUSA_MINUTOS))
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(json.dumps({"hasta": (ahora or time.time()) + minutos * 60}), encoding="utf-8")
    _ultima_mirada[0] = 0.0
    return minutos


def reanudar(archivo=None):
    """Quita la pausa. True si había una."""
    archivo = Path(archivo or ARCHIVO_PAUSA)
    habia = _leer_pausa(archivo) is not None
    archivo.unlink(missing_ok=True)
    _ultima_mirada[0] = 0.0
    return habia


_ultima_mirada: list = [0.0, None]       # (cuándo se miró el archivo, lo que dijo): se lee como mucho una vez por segundo


def pausa_activa(archivo=None, ahora=None):
    """Hasta cuándo (segundos de época) está en pausa, o None. Una pausa que ya ha pasado se borra. Sin `archivo` ni `ahora`, se mira el archivo como
    mucho una vez por segundo (se consulta con cada trozo de audio)."""
    if archivo is None and ahora is None and time.monotonic() - _ultima_mirada[0] < 1.0:
        return _ultima_mirada[1]
    valor = _leer_pausa(archivo, ahora)
    if archivo is None and ahora is None:
        _ultima_mirada[:] = [time.monotonic(), valor]
    return valor


def _leer_pausa(archivo=None, ahora=None):
    import json
    archivo = Path(archivo or ARCHIVO_PAUSA)
    try:
        hasta = float(json.loads(archivo.read_text(encoding="utf-8"))["hasta"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if hasta <= (ahora or time.time()):
        archivo.unlink(missing_ok=True)
        return None
    return hasta


def _cli_pausa(argv):
    if argv[:1] == ["reanudar"]:
        print(T("Vuelvo a escucharte por el manos libres.") if reanudar() else T("El manos libres no estaba en pausa."))
        return 0
    minutos = pausar(argv[1] if len(argv) > 1 else None)
    print(T("Manos libres en pausa {m} minutos: no reacciono a nada salvo a mi nombre con una orden para mí. Para volver antes:  lina manos-libres reanudar", m=minutos))
    return 0


# ----------------------------------------------------------------------------------------------------------------------
# Utilidades de línea de comandos
# ----------------------------------------------------------------------------------------------------------------------
def _probar(frases):
    cfg = Config()
    print(T("Nombre: «{v1}» · variantes: {v2} · prefijos: {v3}", v1=cfg.nombre, v2=cfg.lista('alias') or '—', v3=', '.join(cfg.lista('prefijos'))))
    for f in frases:
        ok, resto = buscar_activacion(f, cfg)
        print((T("✔ ACTIVA ") if ok else T("✘ no activa")) + f"  «{f}»" + (T("  → orden: «{resto}»", resto=resto) if ok and resto else (T("  → esperaría tu orden") if ok else "")))


ARCHIVO_NIVEL = RUT.ESTADO / "nivel_voz.json"     # lo último que midió  lina manos-libres nivel  (solo dos números y el día)


def guardar_nivel(voz, ruido, archivo=None):
    """Guarda el nivel de tu voz (p90 de los bloques de 30 ms) y el del ruido de fondo (p95), para que  lina probar-voz oye  mezcle a tu altura.
    Nunca el audio."""
    import json
    archivo = Path(archivo or ARCHIVO_NIVEL)
    try:
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(json.dumps({"dia": time.strftime("%Y-%m-%d"), "voz": round(float(voz), 4), "ruido": round(float(ruido), 4)}), encoding="utf-8")
    except OSError:
        pass


def leer_nivel(archivo=None):
    """{dia, voz, ruido} de lo último que midió  lina manos-libres nivel, o None."""
    import json
    try:
        d = json.loads(Path(archivo or ARCHIVO_NIVEL).read_text(encoding="utf-8"))
        return d if float(d.get("voz", 0)) > 0 and float(d.get("ruido", -1)) >= 0 else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _nivel():
    import sounddevice as sd
    print(T("Quédate en silencio 3 segundos…"))
    ruido = sd.rec(int(3 * FRECUENCIA), samplerate=FRECUENCIA, channels=1, dtype="float32")
    sd.wait()
    print(T("Ahora di en voz normal: «Oye Lina, ¿qué tiempo hace hoy?» (4 segundos)"))
    voz = sd.rec(int(4 * FRECUENCIA), samplerate=FRECUENCIA, channels=1, dtype="float32")
    sd.wait()

    def niveles(x):
        x = x[:, 0]
        n = len(x) // BLOQUE
        return np.array([float(np.sqrt(np.mean(x[i * BLOQUE:(i + 1) * BLOQUE] ** 2))) for i in range(n)])
    r, v = niveles(ruido), niveles(voz)
    suelo, habla = float(np.percentile(r, 95)), float(np.percentile(v, 90))
    print(T("Ruido de fondo (casi el máximo): {suelo:.4f} · tu voz: {habla:.4f}", suelo=suelo, habla=habla))
    guardar_nivel(habla, suelo)
    if habla < suelo * 2.5:
        print(T("Tu voz apenas se distingue del ruido: acércate al micrófono o súbele la ganancia en los ajustes de sonido."))
        return
    recomendado = max(0.006, round(min(habla * 0.25, max(suelo * 3, 0.008)), 4))
    print(T("Sensibilidad recomendada: {recomendado}", recomendado=recomendado))
    print(T("Ponlo con:  lina config poner activacion.sensibilidad {recomendado}", recomendado=recomendado))


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "probar":
        _probar(sys.argv[2:])
    elif len(sys.argv) >= 2 and sys.argv[1] == "eco":
        sys.exit(configurar_eco(sys.argv[2] if len(sys.argv) > 2 else "instalar"))
    elif len(sys.argv) >= 2 and sys.argv[1] == "nivel":
        _nivel()
    elif len(sys.argv) >= 2 and sys.argv[1] in ("pausa", "reanudar"):
        sys.exit(_cli_pausa(sys.argv[1:]))
    else:
        print(__doc__)
