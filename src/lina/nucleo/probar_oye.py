# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""`lina probar-voz oye` (V6): ¿cuántas veces no se entera el manos libres de «Oye Lina» con música o ruido, y cuánto tarda en avisar?

Sin tu voz: las frases las dicen las voces de Piper que tengas instaladas, a varias velocidades (una voz que sintetiza mal se descarta y se dice). Sin
IA ni red. No cambia ningún ajuste ni la cancelación de eco, y no ejecuta ninguna orden: lo que entiende se apunta y nada más.

- **Digital** (de fábrica): cada frase, a la altura de tu voz (lo que midió  lina manos-libres nivel, --nivel-voz, o 0,2), sobre el ruido de tu sala
  (lo que midió, --ruido-sala, o 0,0075), con un fondo encima (tu música con --musica, ruido generado o una «tele» hecha con otras voces de Piper) a
  varios niveles, pasa en bloques de 30 ms por el mismo manos libres de Lina, con el mismo Whisper y las mismas opciones. El reloj va con el audio,
  más lo que tarda Whisper de verdad. Con fondo, la frase cae en un momento al azar (siempre el mismo) de un fondo que ya sonaba, como en la vida
  real. «En dos tiempos», la orden se dice 0,4 s después del pitido, como hace una persona. Mide el detector, no la sala ni el micrófono.
- **Acústico** (--acustico --salida NOMBRE): las frases salen por una salida de audio que NO es la predeterminada (por ejemplo, los altavoces del
  monitor), mientras tu música suena como siempre; Lina escucha con tu micrófono de siempre. Para el servicio de Lina mientras mide y lo vuelve a
  arrancar al terminar, también si algo falla; si no estaba en marcha, lo deja parado. Lo que oye el micrófono no se guarda ni se escribe en ningún
  sitio (ni lo que transcribe): solo se cuentan pitidos.

Lo sintético se guarda en ~/.cache/lina/probar-oye para que «antes» y «después» usen las mismas entradas (`lina probar-voz oye borrar` lo quita). Los
resultados en ~/.local/state/lina/probar-oye: números y, solo en digital, lo que Whisper transcribió del audio sintético (para saber por qué falla).
"""
import contextlib
import hashlib
import json
import random
import re
import shutil
import signal
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np
from typing import Any

from lina.nucleo import ajustes as AJ
from lina.nucleo import rutas as RUT
from lina.nucleo.idioma import N_, T
from lina.voz import manos_libres as ML

CARPETA = RUT.CACHE / "probar-oye"                 # solo audio sintético (nunca tu voz)
RESULTADOS = RUT.ESTADO / "probar-oye"             # números (y, en digital, lo transcrito del audio sintético)
F = ML.FRECUENCIA
BLOQUE = ML.BLOQUE
NIVELES_DB = (20, 10, 5, 0, -5)                    # voz (RMS de la frase) sobre fondo
VELOCIDADES = (0.9, 1.0, 1.15)                     # length_scale de Piper: más alto = más despacio
NIVEL_VOZ = 0.2                                    # p90 de los bloques de 30 ms, la misma medida que  lina manos-libres nivel
RUIDO_SALA = 0.0075                                # p95 de los bloques en silencio, ídem
VOZ_BAJA = 0.5                                     # la condición «voz baja»: la mitad
POR_CONDICION = 24                                 # frases con el nombre por cada condición
ANTES_S, DESPUES_S = 2.0, 16.0                     # sin fondo: lo que suena antes de la frase; después, 16 s (un trozo que no se calla se cierra a 15)
ANTES_FONDO = (0.5, 15.5)                          # con fondo: cuánto llevaba sonando, al azar (fijo con la semilla)
REACCION_S = 0.4                                   # en dos tiempos, la orden se dice esto después del pitido
ESPERA_PITIDO_S = 16.0                             # se espera al pitido hasta esto (un trozo que no se calla se cierra a 15 s); sin pitido, no hay orden
MAX_NOMBRE_S, MAX_ORDEN_S = 1.6, 3.0               # una voz que tarda más en decirlas sintetiza mal: se descarta
TRAMPAS_MIN = 10                                   # minutos de frases trampa por condición (sin fondo, y 3 fondos × 2 niveles)
NIVELES_TRAMPA_DB = (10, 0)
CADA_TRAMPA_S = 15.0
VOLUMENES_ACUSTICO = (0.35, 0.6, 1.0)              # volumen de la salida por la que habla Piper, en modo acústico
ESPERA_ACUSTICO_S = 8.0                            # tras cada frase, lo que se espera al pitido y a la orden
SEMILLA = 2026

ORDENES = ("pon música", "sube el volumen", "qué hora es", "abre el navegador", "para la música", "baja el volumen")
# Frases sin el nombre, que se parecen a él o empiezan igual: ninguna debería activar a Lina. Algunas lo hacen aunque se transcriban bien («línea» se
# parece a «Lina» más que el umbral de parecido): eso es tolerancia del reconocimiento del nombre, y el informe lo separa.
TRAMPAS = ("Elena, ven un momento", "oye, la línea está ocupada", "limpia la mesa, por favor", "oye, mira esto", "la niña ya está dormida",
           "esa lima no corta nada", "Lena ya ha llegado a casa", "oye, tráeme un vaso de agua", "la cena está lista", "línea dos, por favor",
           "me llamo Celina", "oye, ¿qué hora es?")
TELE = ("Buenas noches, estas son las noticias de la tarde.", "El tiempo para mañana trae lluvias en el norte y sol en el resto.",
        "En deportes, el partido terminó con empate en el último minuto.", "Y ahora, la receta del día: un guiso de lentejas con verduras.",
        "Los mercados han cerrado la semana con pocas variaciones.", "Seguimos después de la publicidad, no se vayan.")

AYUDA = N_("""lina probar-voz oye [--musica RUTA] [--etiqueta NOMBRE] [--nivel-voz N] [--ruido-sala N] [--trampas-min N] [--solo sin-fondo]
                    [--detector volumen|silero|los-dos] [--pista si|no|las-dos] [--bajada si|no] [--todas-las-voces]
    Mide cuántas veces no se entera el manos libres de «Oye Lina» con música, ruido o una tele de fondo, y cuánto tarda en avisar. Las frases las dice
    Piper (nunca tu voz); sin IA ni red; no cambia ningún ajuste ni ejecuta órdenes. --musica: un archivo tuyo de música para el fondo (no sale del
    equipo ni se guarda mezclado). --etiqueta: el nombre con que se guarda el resultado («antes», «despues»…). --nivel-voz y --ruido-sala: la altura
    de tu voz y del ruido de tu sala, como las da  lina manos-libres nivel  (si no las das, usa lo último que midió, o 0,2 y 0,0075).
    --solo sin-fondo: solo la referencia (sin fondo, voz baja y trampas sin fondo), en unos minutos. --detector: cómo se cortan las frases (con
    los-dos, los dos sobre las mismas entradas, y una tabla que los compara); --pista: con o sin la pista temprana. --todas-las-voces: no descarta
    las voces cuyo nombre no entiende Whisper (para repetir una medida hecha antes de que se descartaran).
lina probar-voz oye --en-vivo --con-musica|--sin-musica [--trampas] [--mudas] [--etiqueta NOMBRE] [--guardar-transcripcion] [--con-ia]
    En vivo, con tu voz: te pide una a una 20 frases (diez de un tirón y diez en dos tiempos, siempre las mismas) y tus dos primeras frases de
    reinicio de comandos.txt (cada una de las dos formas, contadas aparte y nunca atendidas), y apunta si te ha oído, cuánto ha tardado en pitar
    desde que acabaste el nombre o la frase, si ha entendido la orden y cuándo bajó el sonido (y cuánto rato en falso). Con
    --trampas, también frases que no deberían activarla. Usa los ajustes que tengas puestos (detector_voz, bajar_al_oir_voz, bajada_provisional,
    bajada_voz_minima, pista_temprana) y lo dice. Para el servicio de Lina mientras mide y lo deja como estaba; las órdenes no se ejecutan y no se
    guarda nada de lo que oye: solo números. --guardar-transcripcion, solo para pruebas: guarda lo que Whisper transcribió en cada frase del guion.
    --mudas: al final, 6 ventanas en las que dices solo el nombre y nada más, para contar las órdenes que salen sin que las digas. --con-ia (con
    --guardar-transcripcion): al terminar, la columna «la entendería Lina» (cada orden pasa por la IA sin ejecutarse, solo con la clave gratuita).
lina probar-voz oye ia INFORME.json
    La columna «la entendería Lina» sobre un informe en vivo ya guardado con --guardar-transcripcion (solo la clave gratuita, con tope de llamadas).
lina probar-voz oye --acustico --salida NOMBRE [--etiqueta NOMBRE] [--detector …] [--pista …] [--todas-las-voces]
    Opcional, si tienes otro altavoz de verdad: las frases las dice Piper por la salida de audio NOMBRE (una que no sea la predeterminada) mientras
    suena tu música, y escucha tu micrófono de siempre. Para el servicio de Lina mientras mide y lo vuelve a arrancar. Lo que oye no se guarda.
lina probar-voz oye salidas      las salidas de audio que hay (y cuál es la predeterminada)
lina probar-voz oye borrar       borra el audio sintético guardado para comparar""")


# ======================================================================================== el audio
def rms(x):
    x = np.asarray(x, dtype=np.float32)
    return float(np.sqrt(np.mean(x * x))) if len(x) else 0.0


def niveles(audio):
    """El RMS de cada bloque de 30 ms."""
    audio = np.asarray(audio, dtype=np.float32)
    n = len(audio) // BLOQUE
    return np.array([rms(audio[i * BLOQUE:(i + 1) * BLOQUE]) for i in range(n)]) if n else np.zeros(0)


def p90(audio):
    """La altura de una voz como la mide  lina manos-libres nivel: el percentil 90 del RMS de sus bloques de 30 ms."""
    n = niveles(audio)
    return float(np.percentile(n, 90)) if len(n) else 0.0


def a_16k(audio, frecuencia):
    """El audio a 16 kHz (interpolación lineal: basta para voz sintética)."""
    audio = np.asarray(audio, dtype=np.float32)
    if frecuencia == F or not len(audio):
        return audio
    n = int(round(len(audio) * F / frecuencia))
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)


def recortar(audio, relativo=0.05):
    """Sin el silencio de delante y de detrás (bloques por debajo del 5 % del más fuerte)."""
    audio = np.asarray(audio, dtype=np.float32)
    n = niveles(audio)
    if not len(n):
        return audio
    altos = np.nonzero(n >= max(n.max() * relativo, 1e-6))[0]
    if not len(altos):
        return audio[:0]
    return audio[altos[0] * BLOQUE:(altos[-1] + 1) * BLOQUE]


def ruido(tipo, segundos, semilla=SEMILLA):
    """Ruido rosa (1/f) o marrón (1/f²) generado, con RMS 1."""
    n = int(segundos * F)
    azar = np.random.default_rng(semilla)
    espectro = np.fft.rfft(azar.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / F)
    f[0] = f[1] if len(f) > 1 else 1.0
    espectro /= (np.sqrt(f) if tipo == "rosa" else f)
    x = np.fft.irfft(espectro, n).astype(np.float32)
    return x / (rms(x) or 1.0)


def sala(n, nivel, semilla=SEMILLA):
    """`n` muestras del ruido de una sala tranquila: ruido rosa con su p95 de bloques en `nivel` (lo que da  lina manos-libres nivel  en silencio)."""
    if nivel <= 0 or n <= 0:
        return np.zeros(max(n, 0), dtype=np.float32)
    x = ruido("rosa", n / F + 0.1, semilla)[:n]
    b = niveles(x)
    p95 = float(np.percentile(b, 95)) if len(b) else 1.0
    return (x * (nivel / (p95 or 1.0))).astype(np.float32)


def mezclar(voz, fondo, inicio, snr_db):
    """`fondo` con `voz` encima a partir de `inicio` (muestras), y el fondo a la altura que da `snr_db` de voz sobre fondo (RMS de la frase y RMS del
    fondo donde suena ella). `snr_db` None: sin fondo (solo la voz sobre silencio)."""
    voz = np.asarray(voz, dtype=np.float32)
    fondo = np.asarray(fondo, dtype=np.float32)
    total = len(fondo)
    salida = np.zeros(total, dtype=np.float32)
    if snr_db is not None:
        ventana = fondo[inicio:inicio + len(voz)]
        r = rms(ventana) or rms(fondo) or 1.0
        salida += fondo * (rms(voz) / r / (10 ** (snr_db / 20)))
    fin = min(total, inicio + len(voz))
    salida[inicio:fin] += voz[:fin - inicio]
    return salida


def trozo(fondo, inicio, n):
    """`n` muestras de `fondo` desde `inicio`, dando la vuelta si hace falta."""
    if not len(fondo):
        return np.zeros(n, dtype=np.float32)
    idx = (np.arange(n) + inicio) % len(fondo)
    return fondo[idx]


def leer_wav(ruta):
    with wave.open(str(ruta), "rb") as w:
        datos = w.readframes(w.getnframes())
        frecuencia, canales, ancho = w.getframerate(), w.getnchannels(), w.getsampwidth()
    x = np.frombuffer(datos, dtype=np.int16 if ancho == 2 else np.int32).astype(np.float32) / (32768.0 if ancho == 2 else 2147483648.0)
    if canales > 1:
        x = x.reshape(-1, canales).mean(axis=1)
    return a_16k(x, frecuencia)


def escribir_wav(ruta, audio):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    datos = (np.clip(np.asarray(audio, dtype=np.float32), -1, 1) * 32767).astype(np.int16)
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(F)
        w.writeframes(datos.tobytes())


def musica(ruta, minutos=10, ejecutar=subprocess.run):
    """Tu archivo de música, a 16 kHz y en mono, decodificado en tu equipo con ffmpeg (como mucho `minutos`), con RMS 1. None si no se puede."""
    if not shutil.which("ffmpeg"):
        return None
    r = ejecutar(["ffmpeg", "-v", "error", "-t", str(minutos * 60), "-i", str(ruta), "-f", "f32le", "-ac", "1", "-ar", str(F), "-"],
                 capture_output=True, timeout=300)
    if r.returncode != 0 or not r.stdout:
        return None
    x = np.frombuffer(r.stdout, dtype=np.float32).copy()
    return x / (rms(x) or 1.0) if len(x) > F else None


# ======================================================================================== las voces de Piper
def voces_instaladas(carpeta=None):
    """[(ruta del modelo, locutor o None)] de las voces de Piper que tienes, con dos locutores como mucho por voz."""
    salida = []
    for modelo in sorted(Path(carpeta or RUT.VOCES).glob("*.onnx")):
        try:
            n = int(json.loads(Path(str(modelo) + ".json").read_text(encoding="utf-8")).get("num_speakers", 1) or 1)
        except (OSError, ValueError):
            n = 1
        salida += [(str(modelo), (i if n > 1 else None)) for i in range(min(n, 2))]
    return salida


def nombre_de_voz(voz):
    modelo, locutor = voz
    return f"{Path(modelo).stem}{'' if locutor is None else '#' + str(locutor)}"


class Piper:
    """Dice frases con Piper y las guarda en la caché (una vez por texto, voz, locutor y velocidad)."""

    def __init__(self, carpeta=CARPETA / "frases", piper=None):
        self.carpeta = Path(carpeta)
        self._piper, self._voces = piper, {}

    def decir(self, texto, modelo, locutor=None, escala=1.0):
        clave = hashlib.sha256(f"{texto}|{modelo}|{locutor}|{escala}".encode()).hexdigest()[:20]
        ruta = self.carpeta / f"{clave}.wav"
        if not ruta.exists():
            from lina.voz import piper_residente as PR
            if self._piper is None:
                import piper as piper_real
                self._piper = piper_real
            ruta.parent.mkdir(parents=True, exist_ok=True)
            temporal = ruta.with_suffix(".tmp.wav")
            PR.sintetizar_con(self._piper, self._voces, {"modelo": modelo, "texto": texto, "salida": str(temporal), "locutor": locutor, "escala": escala})
            temporal.replace(ruta)
        return leer_wav(ruta)


def voces_validas(nombre, voces, decir):
    """([voces que sintetizan bien], [(voz, motivo)] de las que no). Una voz que tarda más de MAX_NOMBRE_S en decir «Oye Nombre» o más de MAX_ORDEN_S
    en decir una orden corta (balbucea o alarga) no vale como referencia."""
    buenas, malas = [], []
    for voz in voces:
        motivo = None
        for escala in VELOCIDADES:
            if len(recortar(decir(f"Oye {nombre.capitalize()}.", *voz, escala))) / F > MAX_NOMBRE_S:
                motivo = T("tarda más de {s} s en decir «Oye {n}»", s=MAX_NOMBRE_S, n=nombre.capitalize())
                break
            larga = max(len(recortar(decir(o.capitalize() + ".", *voz, escala))) / F for o in ORDENES)
            if larga > MAX_ORDEN_S:
                motivo = T("tarda más de {s} s en decir una orden corta", s=MAX_ORDEN_S)
                break
        (malas.append((nombre_de_voz(voz), motivo)) if motivo else buenas.append(voz))
    return buenas, malas


# ======================================================================================== qué se dice
def ensayos(nombre, voces, decir, nivel=NIVEL_VOZ, semilla=SEMILLA):
    """Las frases con el nombre: [{forma, orden, llamada, resto, audio, fin_nombre (s), voz, velocidad}], a la altura `nivel` (p90 de bloques). De una
    frase: `audio` = «Oye Lina» + 0,12 s + la orden. En dos tiempos: `audio` = solo «Oye Lina»; la orden (`resto`) se dice después del pitido."""
    azar = random.Random(semilla)
    combinaciones = [(v, e, o, forma) for v in voces for e in VELOCIDADES for o in ORDENES for forma in ("una_frase", "dos_tiempos")]
    azar.shuffle(combinaciones)
    salida = []
    for voz, escala, orden, forma in combinaciones[:POR_CONDICION]:
        llamada = recortar(decir(f"Oye {nombre.capitalize()}.", *voz, escala))
        resto = recortar(decir(orden.capitalize() + ".", *voz, escala))
        hueco = np.zeros(int(0.12 * F), dtype=np.float32)
        junto = np.concatenate([llamada, hueco, resto])
        g = nivel / (p90(junto) or 1.0)                        # la misma ganancia para todo, como si lo dijera la misma persona
        llamada, resto = (llamada * g).astype(np.float32), (resto * g).astype(np.float32)
        salida.append({"forma": forma, "orden": orden, "llamada": llamada, "resto": resto, "fin_nombre": len(llamada) / F,
                       "audio": (junto * g).astype(np.float32) if forma == "una_frase" else llamada,
                       "voz": nombre_de_voz(voz), "velocidad": escala})
    return salida


def bajar(frases, factor):
    """Las mismas frases, con la voz `factor` veces más baja."""
    return [{**e, "llamada": e["llamada"] * factor, "resto": e["resto"] * factor, "audio": e["audio"] * factor} for e in frases]


def trampas(voces, decir, nivel=NIVEL_VOZ):
    """Las frases trampa, cada una con una voz distinta: [(texto, audio)]."""
    salida = []
    for i, t in enumerate(TRAMPAS):
        a = recortar(decir(t, *voces[i % len(voces)], 1.0))
        salida.append((t, (a * (nivel / (p90(a) or 1.0))).astype(np.float32)))
    return salida


def tele(voces, decir, segundos=600):
    """Una «tele» de fondo: otras voces de Piper hablando sin parar, con RMS 1."""
    trozos = []
    for i, frase in enumerate(TELE * 2):
        trozos += [recortar(decir(frase, *voces[(i + 1) % len(voces)], 1.0)), np.zeros(int(0.25 * F), dtype=np.float32)]
    base = np.concatenate(trozos)
    x = np.tile(base, int(np.ceil(segundos * F / len(base))))[:int(segundos * F)]
    return x / (rms(x) or 1.0)


def fondos(voces, decir, ruta_musica=None):
    """{nombre: fondo con RMS 1}: tu música (si se puede leer), ruido rosa y la tele."""
    salida = {}
    if ruta_musica:
        m = musica(ruta_musica)
        if m is not None:
            salida["música"] = m
    salida["ruido"] = ruido("rosa", 120)
    salida["tele"] = tele(voces, decir)
    return salida


# ======================================================================================== el manos libres en modo medida
class _AsistenteDeMedida:
    """Lo que el manos libres necesita de Lina, sin hacer nada: las órdenes se apuntan y el volumen no se toca."""
    estado = "esperando"
    interrumpiendo = False
    modo_privado = False

    def __init__(self, reloj=lambda: 0.0):
        self.ordenes, self.bajadas, self.subidas, self.reloj = [], [], [], reloj

    def atender_manos_libres(self, texto):
        self.ordenes.append(texto)

    def en_juego(self):
        return False

    def _bajar_sonido(self, dueno=""):
        self.bajadas.append(self.reloj())                  # solo se apunta: el volumen no se toca

    def _subir_sonido(self, dueno=""):
        self.subidas.append(self.reloj())


def config_de_medida(cfg=None):
    """Tus ajustes del manos libres (nombre, otros nombres, prefijos, parecido, sensibilidad), solo leídos y con «activo» a sí en memoria: el banco
    nunca escribe tu config.toml."""
    cfg = cfg or ML.Config(ajustes=AJ.solo_lectura())
    cfg.valores["activo"] = "si"
    cfg.recargar_si_cambio = lambda: False
    return cfg


def oyente(transcribir, cfg, reloj, pitidos, asistente=None, suena=False):
    """Un ManosLibres de verdad, con el detector de frases que diga `cfg` (volumen o silero), pero sin micrófono, sin pitidos ni cambios de volumen
    reales: las bajadas de volumen se apuntan. `suena`: si hay algo sonando (hace falta para la bajada temprana)."""
    a = asistente or _AsistenteDeMedida(reloj)
    ml = ML.ManosLibres(a, transcribir, log=lambda m: None, pitido=lambda f: pitidos.append((f, reloj())), reloj=reloj, cfg=cfg,
                        pactl=lambda *x, **k: "")
    setattr(ml, "_sonido_en_espera_de_orden", lambda: None)   # el volumen no se toca (y sin hilos de temporizador)
    setattr(ml, "_suena_algo", lambda: suena)
    ml.t_config = float("inf")
    return ml, a


def pasar(audio, transcribir, cfg, parar_al_activar=True, orden=None, fin_nombre=0.0, fondo_extra=None, suena=False):
    """El audio por el manos libres, en bloques de 30 ms, con el reloj del audio más lo que tarda Whisper. Si se da `orden` (en dos tiempos), se dice
    REACCION_S después del primer pitido de activación, llegue cuando llegue (como una persona, que espera a oírlo); sin pitido en ESPERA_PITIDO_S, no.
    `fondo_extra(n)` da más fondo si hace falta alargar el audio para que quepa la orden. → {pitidos, ordenes, bajadas, trozos [{ini, fin, texto, activa}]}."""
    audio = np.array(audio, dtype=np.float32)
    tiempo = {"audio": 0.0, "whisper": 0.0}
    pitidos: list = []
    trozos = []

    def reloj():
        return tiempo["audio"] + tiempo["whisper"]

    def medido(x):
        t0 = time.perf_counter()
        try:
            texto = transcribir(x)
        finally:
            tiempo["whisper"] += time.perf_counter() - t0
        trozos.append({"ini": round(tiempo["audio"] - len(x) / F, 2), "fin": round(tiempo["audio"], 2), "texto": texto, "activa": False})
        return texto
    ml, a = oyente(medido, cfg, reloj, pitidos, suena=suena)
    _atar(transcribir, ml)
    dicha = orden is None
    i = 0
    while i + BLOQUE <= len(audio):
        tiempo["audio"] = (i + BLOQUE) / F
        antes = len(pitidos)
        ml.procesar_bloque(audio[i:i + BLOQUE])
        nuevos = [t for f, t in pitidos[antes:] if f == 1000]
        if nuevos and trozos:
            trozos[-1]["activa"] = True
        if not dicha and nuevos and nuevos[0] >= fin_nombre:
            inicio = int((nuevos[0] + REACCION_S) * F)            # el pitido suena a esta hora del reloj: la persona habla un poco después
            falta = inicio + len(orden) + int(DESPUES_S * F) - len(audio)
            if falta > 0:
                audio = np.concatenate([audio, fondo_extra(falta) if fondo_extra else np.zeros(falta, dtype=np.float32)])
            audio[inicio:inicio + len(orden)] += orden
            dicha = True
        if not dicha and tiempo["audio"] > fin_nombre + ESPERA_PITIDO_S:
            dicha = True                                          # nunca hubo pitido: no se da la orden
        i += BLOQUE
        if parar_al_activar and a.ordenes:
            break
    return {"pitidos": pitidos, "ordenes": a.ordenes, "trozos": trozos, "bajadas": a.bajadas}


def orden_entendida(esperada, oidas):
    """¿Alguna orden oída lleva todas las palabras de la esperada (de 3 letras o más, sin tildes)?"""
    claves = [w for w in ML.normalizar(esperada).replace("¿", "").replace("?", "").split() if len(w) >= 3]
    return any(all(w in ML.normalizar(o) for w in claves) for o in oidas)


def _mediana(xs):
    xs = sorted(xs)
    return None if not xs else (xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2)


def _p90(xs):
    xs = sorted(xs)
    return None if not xs else xs[min(len(xs) - 1, int(round(0.9 * (len(xs) - 1))))]


def resumen(filas):
    """De [{detectado, latencia, entendida}] → {n, detectados, pc, mediana, p90, entendidas}."""
    n = len(filas)
    det = [f for f in filas if f["detectado"]]
    lat = [f["latencia"] for f in det if f["latencia"] is not None]
    bajadas = [f["bajada"] for f in filas if f.get("bajada") is not None]
    return {"n": n, "detectados": len(det), "pc": round(100 * len(det) / n, 1) if n else None, "mediana": _mediana(lat), "p90": _p90(lat),
            "entendidas": sum(1 for f in filas if f["entendida"]), "bajada": _mediana(bajadas)}


def por_que(fila, ini_nombre, fin_nombre):
    """Por qué no se detectó: «sin_trozo» (el detector por volumen no abrió ningún trozo donde sonaba el nombre) o «sin_nombre» (hubo trozo y Whisper
    lo transcribió, pero el nombre no se reconoció en el texto). None si se detectó."""
    if fila["detectado"]:
        return None
    sobre = [t for t in fila["trozos"] if t["ini"] <= fin_nombre and t["fin"] >= ini_nombre]
    return "sin_nombre" if sobre else "sin_trozo"


def una(e, transcribir, cfg, fondo, db, nivel_sala, azar):
    """Una frase con el nombre en una condición. → la fila del detalle."""
    antes = ANTES_S if fondo is None else azar.uniform(*ANTES_FONDO)
    inicio = int(antes * F)
    n = inicio + len(e["audio"]) + int(DESPUES_S * F)
    desde = azar.randrange(len(fondo)) if fondo is not None else 0
    base = trozo(fondo, desde, n) if fondo is not None else np.zeros(n, dtype=np.float32)
    mezcla = mezclar(e["audio"] if e["forma"] == "una_frase" else e["llamada"], base, inicio, db)
    escala_fondo = (rms(e["audio"]) / (rms(base[inicio:inicio + len(e["audio"])]) or 1.0) / (10 ** (db / 20))) if fondo is not None else 0.0
    semilla = azar.randrange(1 << 30)

    def mas_fondo(k, _desde=desde + n):
        extra = trozo(fondo, _desde, k) * escala_fondo if fondo is not None else np.zeros(k, dtype=np.float32)
        return extra + sala(k, nivel_sala, semilla + 1)
    mezcla = mezcla + sala(n, nivel_sala, semilla)
    r = pasar(mezcla, transcribir, cfg, orden=None if e["forma"] == "una_frase" else e["resto"], fin_nombre=antes + e["fin_nombre"],
              fondo_extra=mas_fondo, suena=fondo is not None)
    fin_nombre = antes + e["fin_nombre"]
    activa = [t for f, t in r["pitidos"] if f == 1000 and t >= antes]
    fila = {"voz": e["voz"], "velocidad": e["velocidad"], "forma": e["forma"], "orden": e["orden"], "detectado": bool(activa),
            "latencia": (round(activa[0] - fin_nombre, 3) if activa else None), "entendida": orden_entendida(e["orden"], r["ordenes"]),
            "trozos": r["trozos"], "oidas": list(r["ordenes"]),
            "bajada": (round(r["bajadas"][0] - antes, 3) if r["bajadas"] else None)}       # desde que empieza la frase
    fila["fallo"] = por_que(fila, antes, fin_nombre)
    return fila


def trampas_en(transcribir, cfg, frases_trampa, fondo, db, minutos, nivel_sala, azar):
    """`minutos` de frases trampa, una cada CADA_TRAMPA_S, sobre el fondo. → [{frase(s) que sonaban, texto transcrito}] de cada activación."""
    n = int(minutos * 60 * F)
    mezcla = np.zeros(n, dtype=np.float32)
    puestas = []
    t, i = 3.0, 0
    while (t + 6) * F < n:
        texto, voz = frases_trampa[i % len(frases_trampa)]
        inicio = int(t * F)
        mezcla[inicio:inicio + len(voz)] += voz[:max(0, n - inicio)]
        puestas.append((t, t + len(voz) / F, texto))
        t, i = t + CADA_TRAMPA_S, i + 1
    if fondo is not None:
        r_voz = float(np.mean([rms(v) for _, v in frases_trampa]))
        mezcla += trozo(fondo, azar.randrange(len(fondo)), n) * (r_voz / (10 ** (db / 20)))
    mezcla += sala(n, nivel_sala, azar.randrange(1 << 30))
    r = pasar(mezcla, transcribir, cfg, parar_al_activar=False, suena=fondo is not None)
    activaciones = []
    for tr in r["trozos"]:
        if tr["activa"]:
            sonaban = [txt for a, b, txt in puestas if a <= tr["fin"] and b >= tr["ini"]]
            activaciones.append({"frases": sonaban, "texto": tr["texto"]})
    return activaciones, len(puestas), len(r["bajadas"])


def desglose(filas):
    """{"voz": {nombre: [detectados, n]}, "velocidad": …, "forma": …, "fallos": {sin_trozo, sin_nombre}}."""
    salida: dict[str, dict[str, Any]] = {"voz": {}, "velocidad": {}, "forma": {}, "fallos": {"sin_trozo": 0, "sin_nombre": 0}}
    for f in filas:
        for campo in ("voz", "velocidad", "forma"):
            c = salida[campo].setdefault(str(f[campo]), [0, 0])
            c[0] += int(f["detectado"])
            c[1] += 1
        if f["fallo"]:
            salida["fallos"][f["fallo"]] += 1
    return salida


def con_detector(cfg, detector="volumen", pista=False, bajada=False):
    """`cfg` con el detector de frases, la pista temprana y la bajada al oír una voz pedidos, solo en memoria (en el banco digital la bajada solo se
    apunta: no cambia lo que se oye)."""
    cfg.valores["detector_voz"] = detector
    cfg.valores["bajar_al_oir_voz"] = "si" if bajada else "no"
    cfg.valores["pista_temprana"] = "si" if pista else "no"
    return cfg


def nombre_variante(detector, pista):
    return detector + (" + pista" if pista else "")


def medir_digital(transcribir, cfg, frases, frases_trampa, fondos_, minutos_trampa=TRAMPAS_MIN, nivel_sala=RUIDO_SALA, solo_sin_fondo=False,
                  avance=lambda t: None, semilla=SEMILLA, detector="volumen", pista=False, bajada=False):
    """→ {"condiciones": {clave: resumen}, "falsas": {clave: [activaciones, minutos, frases puestas, bajadas]}, "desglose": {clave: …},
    "detalle": {"frases": {clave: filas}, "trampas": {clave: activaciones}}}. Lo del detalle es solo de audio sintético. Con la misma semilla, las mismas
    mezclas sea cual sea el detector."""
    con_detector(cfg, detector, pista, bajada)
    azar = random.Random(semilla)
    condiciones, desgloses, detalle_frases = {}, {}, {}
    planes: list[tuple] = [(T("sin fondo"), frases, None, None), (T("sin fondo, voz baja"), bajar(frases, VOZ_BAJA), None, None)]
    if not solo_sin_fondo:
        planes += [(f"{nombre} {db:+d} dB", frases, f, db) for nombre, f in fondos_.items() for db in NIVELES_DB]
    for clave, lista, fondo, db in planes:
        filas = [una(e, transcribir, cfg, fondo, db, nivel_sala, azar) for e in lista]
        condiciones[clave], desgloses[clave], detalle_frases[clave] = resumen(filas), desglose(filas), filas
        avance(T("  {clave}: {d} de {n}", clave=clave, d=condiciones[clave]["detectados"], n=condiciones[clave]["n"]))
    falsas, detalle_trampas = {}, {}
    planes_t: list[tuple] = [(T("sin fondo"), None, None)]
    if not solo_sin_fondo:
        planes_t += [(f"{nombre} {db:+d} dB", f, db) for nombre, f in fondos_.items() for db in NIVELES_TRAMPA_DB]
    for clave, fondo, db in planes_t:
        activaciones, puestas, bajadas = trampas_en(transcribir, cfg, frases_trampa, fondo, db, minutos_trampa, nivel_sala, azar)
        falsas[clave], detalle_trampas[clave] = [len(activaciones), minutos_trampa, puestas, bajadas], activaciones
        avance(T("  trampas, {clave}: {n} activaciones", clave=clave, n=len(activaciones)))
    return {"condiciones": condiciones, "falsas": falsas, "desglose": desgloses, "detalle": {"frases": detalle_frases, "trampas": detalle_trampas}}


# ======================================================================================== antes de medir: lo que Whisper entiende sin fondo
def _limpia(audio):
    """La frase con medio segundo de silencio a cada lado, como la oiría Whisper sola."""
    pausa = np.zeros(int(0.5 * F), dtype=np.float32)
    return np.concatenate([pausa, np.asarray(audio, dtype=np.float32), pausa])


def voces_entendidas(nombre, voces, decir, transcribir, cfg, nivel=NIVEL_VOZ):
    """([voces], [(voz, motivo)]): una voz con la que Whisper no entiende el nombre ni sin fondo (en 2 de las 3 velocidades o más, mirando «Oye
    Nombre.» sola) no sirve de referencia: se descarta y se dice, con lo que oyó. Es lo mismo sea cual sea el detector de frases."""
    buenas, malas = [], []
    for voz in voces:
        oidos, fallos = [], 0
        for escala in VELOCIDADES:
            a = recortar(decir(f"Oye {nombre.capitalize()}.", *voz, escala))
            texto = (transcribir(_limpia(a * (nivel / (p90(a) or 1.0)))) or "").strip()
            oidos.append(texto)
            if not ML.buscar_activacion(texto, cfg)[0]:
                fallos += 1
        if fallos >= 2:
            malas.append((nombre_de_voz(voz), T("Whisper no le entiende el nombre ni sin fondo: «{oido}»", oido=" | ".join(oidos)[:120])))
        else:
            buenas.append(voz)
    return buenas, malas


def clasificar_trampas(frases_trampa, transcribir, cfg):
    """{frase: {"clase": «dudosa»|«real», "limpia": lo que transcribe Whisper de ella sola}}. Dudosa: lo transcrito, sin fondo, ya activa a Lina (lleva
    el nombre o algo casi idéntico, como «línea» o «Lina ya…»); entonces activarla dice algo de la tolerancia del nombre, no del ruido. Real: no."""
    salida = {}
    for texto, audio in frases_trampa:
        limpia = (transcribir(_limpia(audio)) or "").strip()
        salida[texto] = {"clase": "dudosa" if ML.buscar_activacion(limpia, cfg)[0] else "real", "limpia": limpia}
    return salida


def por_frase(detalle_trampas, clases):
    """{frase: {condición: activaciones}}, con las frases en el orden de TRAMPAS."""
    salida: dict[str, dict] = {t: {} for t in clases}
    for clave, activaciones in detalle_trampas.items():
        for a in activaciones:
            for f in a["frases"]:
                salida.setdefault(f, {})[clave] = salida.get(f, {}).get(clave, 0) + 1
    return salida


# ======================================================================================== el modo acústico
class Servicio:
    """El servicio de Lina: se para para medir y se deja como estaba, pase lo que pase. Solo `systemctl --user stop|start|is-active lina.service`."""
    UNIDAD = "lina.service"

    def __init__(self, ejecutar=subprocess.run, salida=print):
        self.ejecutar, self.salida = ejecutar, salida
        self.estaba = False

    def activo(self):
        return self.ejecutar(["systemctl", "--user", "is-active", "--quiet", self.UNIDAD], capture_output=True, text=True, timeout=20).returncode == 0

    def __enter__(self):
        self.estaba = self.activo()
        if self.estaba:
            self.salida(T("Paro el servicio de Lina mientras mido (lo vuelvo a arrancar al terminar)…"))
            self.ejecutar(["systemctl", "--user", "stop", self.UNIDAD], capture_output=True, text=True, timeout=60)
            if self.activo():
                raise RuntimeError(T("No he podido parar el servicio de Lina: no mido nada."))
        return self

    def __exit__(self, *exc):
        if not self.estaba:
            return False
        r = self.ejecutar(["systemctl", "--user", "start", self.UNIDAD], capture_output=True, text=True, timeout=60)
        if r.returncode == 0 and self.activo():
            self.salida(T("Servicio de Lina arrancado de nuevo, como estaba."))
        else:
            self.salida(T("OJO: no he podido volver a arrancar el servicio de Lina. Arráncalo con:  systemctl --user start lina.service"))
        return False


@contextlib.contextmanager
def _senales_como_interrupcion():
    """Que cerrar la terminal o un kill normal también pasen por el «finally» (y el servicio se arranque de nuevo)."""
    antes = {}

    def manejar(*_):
        raise KeyboardInterrupt
    for s in (signal.SIGTERM, signal.SIGHUP):
        try:
            antes[s] = signal.signal(s, manejar)
        except (ValueError, OSError):
            pass
    try:
        yield
    finally:
        for s, h in antes.items():
            with contextlib.suppress(ValueError, OSError):
                signal.signal(s, h)


def salidas(pactl=ML.pactl):
    """([nombres de las salidas de audio], la predeterminada)."""
    nombres = [l.split("\t")[1] for l in pactl("list", "short", "sinks").splitlines() if l.count("\t") >= 1]
    return nombres, pactl("get-default-sink").strip()


def lina_fuera_del_servicio(servicio_activo, pid=RUT.PID):
    """¿Hay una Lina en marcha que no es el servicio (por ejemplo, lanzada a mano)? Esa no se para: se avisa."""
    if servicio_activo:
        return False
    try:
        n = int(Path(pid).read_text().strip())
        Path(f"/proc/{n}").stat()
        return True
    except (OSError, ValueError):
        return False


def reproducir(ruta, salida_audio, volumen, ejecutar=subprocess.run):
    """La frase por la salida de audio dada, sin tocar la predeterminada ni ningún volumen del sistema."""
    if shutil.which("pw-play"):
        orden = ["pw-play", "--target", salida_audio, "--volume", f"{volumen:.2f}", str(ruta)]
    else:
        orden = ["paplay", f"--device={salida_audio}", f"--volume={int(volumen * 65536)}", str(ruta)]
    ejecutar(orden, capture_output=True, timeout=60)


def _wav_de(audio):
    ruta = CARPETA / "acustico" / f"{hashlib.sha256(np.asarray(audio, dtype=np.float32).tobytes()).hexdigest()[:16]}.wav"
    if not ruta.exists():
        escribir_wav(ruta, audio)
    return ruta


def medir_acustico(transcribir, cfg, frases, frases_trampa, salida_audio, abrir_micro=None, ejecutar=subprocess.run, reloj=time.time, salida=print,
                   semilla=SEMILLA, detector="volumen", pista=False):
    """Con el micrófono de verdad (el predeterminado, sea cual sea) y las frases por `salida_audio`. En dos tiempos, la orden se pone REACCION_S después
    del pitido (si lo hay). → {"condiciones", "falsas"} por volumen de la frase. Nada de lo que llega del micrófono se guarda, ni lo transcrito. La
    bajada temprana del volumen se apunta pero no se hace (el banco no toca el volumen): lo que oye el micrófono es siempre con la música a tu volumen."""
    import queue
    cola: queue.Queue = queue.Queue(maxsize=2000)
    pitidos: list = []
    ml, a = oyente(transcribir, con_detector(cfg, detector, pista), reloj, pitidos, suena=True)
    _atar(transcribir, ml)
    parar = threading.Event()

    def trabajar():
        while not parar.is_set():
            try:
                bloque = cola.get(timeout=0.2)
            except queue.Empty:
                ml.tic()
                continue
            ml.procesar_bloque(bloque)
    if abrir_micro is None:
        import sounddevice as sd

        def abrir_micro(meter):
            return sd.InputStream(samplerate=F, channels=1, dtype="float32", blocksize=BLOQUE, callback=lambda d, *_: meter(d[:, 0].copy()))
    azar = random.Random(semilla)
    plan = [("frase", e, v) for e in frases for v in VOLUMENES_ACUSTICO] + [("trampa", t, v) for t in frases_trampa for v in VOLUMENES_ACUSTICO]
    azar.shuffle(plan)
    filas: dict[Any, list] = {v: [] for v in VOLUMENES_ACUSTICO}
    falsas = {v: 0 for v in VOLUMENES_ACUSTICO}
    hilo = threading.Thread(target=trabajar, daemon=True)
    with abrir_micro(lambda b: cola.put_nowait(b) if not cola.full() else None):
        hilo.start()
        try:
            for k, (tipo, cosa, volumen) in enumerate(plan, 1):
                ml.modo, a.ordenes[:] = None, []
                antes = len(pitidos)
                t0 = reloj()
                if tipo == "trampa":
                    reproducir(_wav_de(cosa[1]), salida_audio, volumen, ejecutar)
                elif cosa["forma"] == "una_frase":
                    reproducir(_wav_de(cosa["audio"]), salida_audio, volumen, ejecutar)
                else:
                    reproducir(_wav_de(cosa["llamada"]), salida_audio, volumen, ejecutar)
                    hasta = reloj() + ESPERA_PITIDO_S
                    while reloj() < hasta and not [f for f, _ in pitidos[antes:] if f == 1000]:
                        time.sleep(0.05)
                    if [f for f, _ in pitidos[antes:] if f == 1000]:
                        time.sleep(REACCION_S)
                        reproducir(_wav_de(cosa["resto"]), salida_audio, volumen, ejecutar)
                time.sleep(ESPERA_ACUSTICO_S)
                nuevos = [t for f, t in pitidos[antes:] if f == 1000]
                if tipo == "frase":
                    fin_nombre = t0 + cosa["fin_nombre"]
                    filas[volumen].append({"detectado": bool(nuevos), "latencia": (round(nuevos[0] - fin_nombre, 3) if nuevos else None),
                                           "entendida": orden_entendida(cosa["orden"], list(a.ordenes)), "forma": cosa["forma"]})
                else:
                    falsas[volumen] += len(nuevos)
                if k % 10 == 0:
                    salida(T("  {k} de {n}…", k=k, n=len(plan)))
        finally:
            parar.set()
            hilo.join(5)
    minutos = len(frases_trampa) * (ESPERA_ACUSTICO_S + 3) / 60
    return {"condiciones": {f"volumen {v:.2f}": resumen(f) for v, f in filas.items()},
            "falsas": {f"volumen {v:.2f}": [n, round(minutos, 1), len(frases_trampa)] for v, n in falsas.items()}}


# ======================================================================================== el modo en vivo: hablas tú
# La misma lista cada vez y en el mismo orden, para comparar una configuración con otra. «{n}» es el nombre que tengas puesto. Las órdenes no se
# ejecutan: solo se apunta si se entendieron.
EN_VIVO_UNA = ("pon música", "baja el volumen", "sube el volumen", "qué hora es", "para la música", "abre el navegador", "qué día es hoy",
               "pon la siguiente canción", "qué tiempo hace", "silencia el sonido")
EN_VIVO_DOS = ("abre la calculadora", "baja el volumen", "pon música relajante", "qué hora es", "cierra la ventana", "sube un poco el volumen",
               "para la música", "abre el navegador", "qué día es mañana", "pon la radio")
VENTANA_UNA_S, VENTANA_DOS_S = 12.0, 18.0          # cuánto se escucha cada frase como mucho
ANTES_DE_HABLAR_S = 1.5                            # entre que sale la frase en pantalla y el «Ahora»
PAUSA_VIVO_S = 3.0                                 # entre una frase y la siguiente
COLA_VIVO_S = 1.0                                  # tras entender la orden, un poco más por si llega algo
VENTANA_MUDA_S = 12.0                              # la ventana muda: el nombre, el pitido y los 6 s que Lina espera la orden, con margen
MUDAS = 6                                          # cuántas ventanas mudas con --mudas


def frases_en_vivo(nombre, reinicio=()):
    """[{forma, nombre, orden, dicho}]: diez de un tirón y diez en dos tiempos, intercaladas, siempre en el mismo orden. Con `reinicio` (tus frases de
    reinicio de comandos.txt), detrás de esas veinte, cada una de un tirón y en dos tiempos, marcadas con «reinicio» (se cuentan aparte)."""
    n = nombre.capitalize()
    salida: list[dict[str, Any]] = []
    for una, dos in zip(EN_VIVO_UNA, EN_VIVO_DOS):
        salida.append({"forma": "una_frase", "orden": una, "dicho": f"Oye {n}, {una}"})
        salida.append({"forma": "dos_tiempos", "orden": dos, "dicho": f"Oye {n}  …(pitido)…  {dos}"})
    for frase in reinicio:
        frase = str(frase).strip()
        if frase:
            salida.append({"forma": "una_frase", "orden": frase, "dicho": f"Oye {n}, {frase}", "reinicio": True})
            salida.append({"forma": "dos_tiempos", "orden": frase, "dicho": f"Oye {n}  …(pitido)…  {frase}", "reinicio": True})
    return salida


def eco_de_pista(texto, pista, cfg):
    """¿El trozo es, entero, algo que Whisper repite de su pista? Cada frase del trozo (o de lo que va detrás del nombre, si empieza por él) es un
    tramo seguido de una frase o un elemento de `pista` («Olvida.», «Nueva conversación.»). Solo para contar en el informe: Lina no decide nada con
    esto. `pista` es la de tu vocabulario y tus frases de reinicio, sin el «Oye Lina» del principio (si no, el nombre solo contaría como eco)."""
    llamada, resto = ML.buscar_activacion(texto, cfg)
    def palabras(x):
        return " ".join(re.findall(r"[a-zñ0-9]+", ML.normalizar(x)))
    frases = [p for p in (palabras(x) for x in re.split(r"[.,;:¿?¡!]", resto if llamada else str(texto or ""))) if p]
    elementos = [p for p in (palabras(x) for x in re.split(r"[.,;:¿?¡!]", str(pista or ""))) if p]
    return bool(frases and elementos) and all(any(f" {f} " in f" {e} " for e in elementos) for f in frases)


class _AsistenteEnVivo(_AsistenteDeMedida):
    """En vivo, el manos libres se porta como el de Lina: pita de verdad y baja y sube el sonido como lo hace ella (con tus ajustes de [sonido], y la
    bajada provisional a su nivel). Las órdenes no se ejecutan: se apuntan. Cada bajada se apunta con su hora y su nivel."""

    def __init__(self, reloj, atenuador=None):
        super().__init__(reloj)
        self.atenuador = atenuador
        self.niveles = []

    def _bajar_sonido(self, dueno="", nivel=None):
        super()._bajar_sonido(dueno)
        try:
            aj = AJ.solo_lectura()
            completo = max(0, min(100, int(aj.get("sonido", "volumen_al_escuchar"))))
            self.niveles.append(completo if nivel is None else int(nivel))
            if self.atenuador is not None and aj.get("sonido", "bajar_al_escuchar"):
                self.atenuador.nivel = completo
                self.atenuador.bajar(dueno, nivel)
        except Exception:
            pass

    def _subir_sonido(self, dueno=""):
        super()._subir_sonido(dueno)
        try:
            if self.atenuador is not None:
                self.atenuador.subir(dueno)
        except Exception:
            pass


def _medidor_de_voz():
    """Para medir cuándo terminas de hablar, aparte de cómo corte las frases el manos libres: Silero si se puede cargar; si no, el volumen."""
    try:
        d = ML.DetectorSilero()
        return lambda b: d.prob(b) >= 0.5
    except Exception:
        return lambda b: rms(b) >= 0.02


def evaluar_en_vivo(frase, pitidos, fines_de_voz, ordenes, t0):
    """Una frase dicha en vivo → {forma, orden, detectado, latencia, entendida}. `pitidos`: [(frecuencia, hora)] desde t0; `fines_de_voz`: [hora] en que
    terminó cada tramo de voz que se oyó. La latencia es desde que terminaste de decir el nombre (en dos tiempos, el nombre va solo) o la frase entera
    (de un tirón) hasta el pitido; si pita antes de que acabes (pista temprana), sale negativa."""
    activa = [t for f, t in pitidos if f == 1000 and t >= t0]
    latencia = None
    if activa:
        if frase["forma"] == "dos_tiempos":
            antes = [t for t in fines_de_voz if t0 <= t <= activa[0]]
            latencia = round(activa[0] - antes[-1], 3) if antes else None
        else:
            despues = [t for t in fines_de_voz if t >= t0]
            ultimo = [t for t in despues if t <= activa[0] + 3.0]
            latencia = round(activa[0] - ultimo[-1], 3) if ultimo else None
    return {"forma": frase["forma"], "orden": frase["orden"], "detectado": bool(activa), "latencia": latencia,
            "entendida": orden_entendida(frase["orden"], ordenes)}


def bajadas_de(bajadas, subidas, pitidos, t0, hasta):
    """Las bajadas del sonido en una ventana: → {"bajo": ¿bajó?, "antes_del_pitido": s que bajó antes del pitido (si lo hubo), "en_falso": s que estuvo
    bajo sin que hubiera nombre (si no lo hubo), "nivel": el primer nivel al que bajó}."""
    propias = [t for t in bajadas if t0 <= t <= hasta]
    if not propias:
        return {"bajo": False, "antes_del_pitido": None, "en_falso": None}
    activa = [t for f, t in pitidos if f == 1000 and t >= t0]
    if activa:
        return {"bajo": True, "antes_del_pitido": round(activa[0] - propias[0], 3), "en_falso": None}
    vuelta = [t for t in subidas if t >= propias[0]]
    return {"bajo": True, "antes_del_pitido": None, "en_falso": round((vuelta[0] if vuelta else hasta) - propias[0], 3)}


def medir_en_vivo(transcribir, cfg, frases, trampas_vivo, salida=print, entrada=input, abrir_micro=None, pitar=None, atenuador=None, medidor=None,
                  reloj=time.monotonic, dormir=time.sleep, guardar_transcripcion=False, mudas=0, pista_antigua=None, es_reinicio=None):
    """Tú dices las frases, una a una, con tu micrófono de siempre y con los ajustes que tengas puestos (el detector de frases, la bajada al oír una voz
    y su nivel, la pista temprana). → {"frases": [filas], "trampas": {frase: {activaciones, bajada…}}}. De fábrica no se guarda nada de lo que se oye ni
    de lo que se transcribe; con `guardar_transcripcion` (solo para pruebas), lo que Whisper transcribió en la ventana de cada frase del guion.
    `pista_antigua` (la pista con tus frases de reinicio): en cada ventana se cuentan los trozos que son eco de ella, solo el número (salvo en las de
    tus frases de reinicio, donde lo que dices es igual que su eco). Las órdenes de
    reinicio se apuntan como las demás, nunca se atienden: se mira con `es_reinicio` (el mismo código que usa Lina) si Lina habría reiniciado."""
    import queue
    cola: queue.Queue = queue.Queue(maxsize=4000)
    pitidos: list = []
    fines: list = []
    es_voz = medidor or _medidor_de_voz()
    oido: dict[str, Any] = {"activa": False, "trozos": [], "ecos": 0}
    if pista_antigua is None:
        pista_antigua = getattr(transcribir, "pista_antigua", None)
    if es_reinicio is None:
        from lina.nucleo import comandos as C
        es_reinicio = C.quiere_reiniciar

    def pitido(f):
        pitidos.append((f, reloj()))
        if pitar:
            pitar(f)

    def transcribir_y_apuntar(audio):
        texto = transcribir(audio)
        if guardar_transcripcion and oido["activa"]:          # solo dentro de la ventana de una frase del guion
            oido["trozos"].append({"texto": texto, "dur": round(len(audio) / F, 2)})
        if pista_antigua and oido["activa"] and texto and eco_de_pista(texto, pista_antigua, cfg):
            oido["ecos"] += 1                                  # solo el número, nunca el texto
        return texto
    a = _AsistenteEnVivo(reloj, atenuador)
    ml = ML.ManosLibres(a, transcribir_y_apuntar, log=lambda m: None, pitido=pitido, reloj=reloj, cfg=cfg)
    _atar(transcribir, ml)
    parar = threading.Event()
    estado = {"en_voz": False, "ultima": None}

    def trabajar():
        while not parar.is_set():
            try:
                bloque, hora = cola.get(timeout=0.2)
            except queue.Empty:
                ml.tic()
                continue
            if es_voz(bloque):
                estado["en_voz"], estado["ultima"] = True, hora
            elif estado["en_voz"] and estado["ultima"] is not None and hora - estado["ultima"] > 0.3:
                fines.append(estado["ultima"])                 # terminó un tramo de voz (0,3 s sin voz)
                estado["en_voz"] = False
            ml.procesar_bloque(bloque)
    if abrir_micro is None:
        import sounddevice as sd

        def abrir_micro(meter):
            return sd.InputStream(samplerate=F, channels=1, dtype="float32", blocksize=BLOQUE, callback=lambda d, *_: meter(d[:, 0].copy()))
    hilo = threading.Thread(target=trabajar, daemon=True)
    filas, cuenta_trampas, ventanas_mudas = [], {}, []
    with abrir_micro(lambda b: cola.put_nowait((b, reloj())) if not cola.full() else None):
        hilo.start()
        try:
            plan = [("frase", f) for f in frases] + [("trampa", t) for t in trampas_vivo] + [("muda", i) for i in range(mudas)]
            for k, (tipo, cosa) in enumerate(plan, 1):
                if tipo == "muda":
                    salida(T("\nFrase {k} de {n} (muda): di solo  «Oye {nombre}», espera el pitido y NO digas nada más", k=k, n=len(plan),
                             nombre=cfg.nombre.capitalize()))
                elif tipo == "frase":
                    salida(T("\nFrase {k} de {n}{dos}: di  «{dicho}»", k=k, n=len(plan),
                             dos=T(" (en dos tiempos: el nombre, espera el pitido y luego la orden)") if cosa["forma"] == "dos_tiempos" else "",
                             dicho=cosa["dicho"]))
                else:
                    salida(T("\nFrase {k} de {n} (trampa: no debería activarse): di  «{dicho}»", k=k, n=len(plan), dicho=cosa))
                dormir(ANTES_DE_HABLAR_S)
                ml.modo, a.ordenes[:] = None, []
                ml.olvidar_pausa_falsa()                 # cada frase del guion, como si fuera la primera: un guion no es una conversación
                t0, antes, n_bajadas = reloj(), len(pitidos), len(a.bajadas)
                descartes_antes, pronto_antes = dict(ml.descartes), len(ml.soltadas_pronto)
                oido["trozos"], oido["ecos"], oido["activa"] = [], 0, True
                salida(T("  Ahora."))
                ventana = (VENTANA_MUDA_S if tipo == "muda" else VENTANA_DOS_S if tipo == "frase" and cosa["forma"] == "dos_tiempos"
                           else VENTANA_UNA_S)
                fin = t0 + ventana
                while reloj() < fin:
                    if tipo == "frase" and a.ordenes:
                        dormir(COLA_VIVO_S)
                        break
                    dormir(0.05)
                oido["activa"] = False
                trozos, ordenes = list(oido["trozos"]), list(a.ordenes)
                ml.modo, a.ordenes[:] = None, []
                dormir(PAUSA_VIVO_S)                                  # en la pausa vuelve el sonido: así se sabe cuánto estuvo bajo
                bajada = bajadas_de(a.bajadas[n_bajadas:], a.subidas, pitidos[antes:], t0, reloj())
                descartes = {m: n - descartes_antes.get(m, 0) for m, n in ml.descartes.items() if n - descartes_antes.get(m, 0)}
                pitado = [t for fr, t in pitidos[antes:] if fr == 1000]
                pronto = [t for t in ml.soltadas_pronto[pronto_antes:] if pitado and t < pitado[-1]]
                extra = {"descartes": descartes, "devuelta_pronto": len(pronto)}
                pedido = tipo == "frase" and cosa.get("reinicio")
                if pista_antigua and not pedido:                # al decir tú tu frase de reinicio, lo oído es igual que su eco: ahí no se cuenta
                    extra["ecos"] = oido["ecos"]
                extra["reinicio_sin_pedirlo"] = 0 if pedido else sum(1 for o in ordenes if es_reinicio(o))   # habría borrado tu conversación
                if tipo == "muda":
                    ventanas_mudas.append({"pitido": bool(pitado), "fantasma": ordenes, **extra, **({"transcripcion": trozos} if guardar_transcripcion else {})})
                    salida(T("  → {r}", r=T("ha salido una orden sin que dijeras nada") if ordenes else
                                          (T("bien: ninguna orden") if pitado else T("no te ha oído el nombre (no cuenta)"))))
                    continue
                bajada.update(extra)
                if tipo == "frase":
                    f = {**evaluar_en_vivo(cosa, pitidos[antes:], list(fines), ordenes, t0), **bajada}
                    if cosa.get("reinicio"):                    # entendida si Lina habría reiniciado (sin hacerlo)
                        f["reinicio"], f["entendida"] = True, any(es_reinicio(o) for o in ordenes)
                    if guardar_transcripcion:
                        f["transcripcion"], f["oidas"] = trozos, ordenes
                    filas.append(f)
                    salida(T("  → {r}", r=(T("te ha oído") + (T(" ({s} s)", s=f"{f['latencia']:.2f}") if f["latencia"] is not None else "")
                                           + (T(", y ha entendido la orden") if f["entendida"] else T(", pero no la orden")))
                                          if f["detectado"] else T("no te ha oído")))
                else:
                    n = len([1 for fr, t in pitidos[antes:] if fr == 1000])
                    cuenta_trampas[cosa] = {"activaciones": n, **bajada, **({"transcripcion": trozos} if guardar_transcripcion else {})}
                    salida(T("  → {r}", r=T("se ha activado (no debía)") if n else T("no se ha activado, bien")))
        finally:
            parar.set()
            hilo.join(5)
            ml.modo = None
    return {"frases": filas, "trampas": cuenta_trampas, "mudas": ventanas_mudas}


def informe_en_vivo(datos, etiqueta, ajustes, condicion, cfg=None):
    """El informe del modo en vivo: con qué ajustes, la detección, los tiempos (separados de un tirón y en dos tiempos), las bajadas del sonido (cuántas
    en falso y cuánto rato) y las trampas, por frase; y, si se guardó, lo que transcribió Whisper en cada frase del guion."""
    lineas = [T("«Oye Lina» · en vivo, con tu voz · {condicion} · {etiqueta}", condicion=condicion, etiqueta=etiqueta),
              T("Ajustes en uso: detector_voz = {d} · bajar_al_oir_voz = {b} · pista_temprana = {p}", d=ajustes["detector_voz"],
                b=ajustes["bajar_al_oir_voz"], p=ajustes["pista_temprana"])]
    if "bajada_provisional" in ajustes:
        lineas.append(T("Bajada: provisional al {bp} % · al oír el nombre, al {ve} % · voz mínima {vm}", bp=ajustes["bajada_provisional"],
                        ve=ajustes["volumen_al_escuchar"], vm=ajustes["bajada_voz_minima"]))
    if "filtrar_alucinaciones" in ajustes:
        lineas.append(T("filtrar_alucinaciones = {f} · pista_ligera = {p}", f=ajustes["filtrar_alucinaciones"], p=ajustes["pista_ligera"]))
    lineas.append("")
    todas_filas = datos["frases"]
    filas = [f for f in todas_filas if not f.get("reinicio")]   # las veinte de siempre: comparables con las pasadas de antes
    for forma, titulo, que in (("una_frase", T("De un tirón"), T("fin de la frase→pitido")), ("dos_tiempos", T("En dos tiempos"), T("fin del nombre→pitido"))):
        r = resumen([f for f in filas if f["forma"] == forma])
        if r["n"]:
            lineas.append(T("{titulo}: {d} de {n} ({pc} %) · {que}: mediana {m} · p90 {p} · orden entendida {e} de {n}", titulo=titulo, d=r["detectados"],
                            n=r["n"], pc=r["pc"], que=que, m=_seg(r["mediana"]), p=_seg(r["p90"]), e=r["entendidas"]))
    total = resumen(filas)
    if total["n"]:
        lineas.append(T("En total: {d} de {n} ({pc} %)", d=total["detectados"], n=total["n"], pc=total["pc"]))
    de_reinicio = [f for f in todas_filas if f.get("reinicio")]
    if de_reinicio:
        r, demas = resumen(de_reinicio), resumen(filas)
        partes = {forma: resumen([f for f in de_reinicio if f["forma"] == forma]) for forma in ("una_frase", "dos_tiempos")}
        lineas.append(T("Tus frases de reinicio: nombre {d} de {n} · reinicio entendido {e} de {n} (de un tirón {e1} de {n1}, en dos tiempos {e2} de {n2}) · "
                        "las demás órdenes del guion: {o} de {m}", d=r["detectados"], n=r["n"], e=r["entendidas"], e1=partes["una_frase"]["entendidas"],
                        n1=partes["una_frase"]["n"], e2=partes["dos_tiempos"]["entendidas"], n2=partes["dos_tiempos"]["n"], o=demas["entendidas"], m=demas["n"]))
    if any(f.get("ia") for f in filas):
        from lina.nucleo import probar_oye_ia as PIA
        for forma, (si, revisar, n) in PIA.resumen(filas).items():
            lineas.append(T("  la entendería Lina, {forma}: {s} de {n} (y {r} por revisar)", forma=forma, s=si, n=n, r=revisar))
        info = datos.get("ia") or {}
        if info:
            lineas.append(T("  (con la IA y la clave gratuita: {m} órdenes, {l} llamadas{p})", m=info.get("miradas", 0), l=info.get("llamadas", 0),
                            p=T("; parado: {p}", p=info["parada"]) if info.get("parada") else ""))
    trampas = datos["trampas"]
    def _n(v):
        return v["activaciones"] if isinstance(v, dict) else v
    con_bajada = [f for f in filas if f.get("bajo")] + [v for v in trampas.values() if isinstance(v, dict) and v.get("bajo")]
    if con_bajada:
        antes = [f["antes_del_pitido"] for f in filas if f.get("antes_del_pitido") is not None]
        falsas = [x["en_falso"] for x in con_bajada if x.get("en_falso") is not None]
        lineas += ["", T("Bajadas del sonido: con nombre, {a} veces, mediana {ma} antes del pitido · en falso (sin nombre), {f} veces, mediana {mf} bajo, "
                         "{t} en total", a=len(antes), ma=_seg(_mediana(antes)), f=len(falsas), mf=_seg(_mediana(falsas)), t=_seg(sum(falsas) if falsas else 0.0))]
    todas = todas_filas + [v for v in trampas.values() if isinstance(v, dict)] + list(datos.get("mudas") or [])
    if any("ecos" in x for x in todas):
        lineas += ["", T("Eco de la pista de antes (tus frases de reinicio o tu vocabulario repetidos por Whisper): {n} trozos",
                         n=sum(int(x.get("ecos") or 0) for x in todas))]
    if any("reinicio_sin_pedirlo" in x for x in todas):
        lineas.append(T("Reinicios que no pediste (habrían borrado tu conversación): {n}", n=sum(int(x.get("reinicio_sin_pedirlo") or 0) for x in todas)))
    descartes: dict = {}
    for x in todas:
        for m, n in (x.get("descartes") or {}).items():
            descartes[m] = descartes.get(m, 0) + n
    if descartes:
        nombres = {"confianza": T("poco fiable según Whisper"), "eco": T("eco de su pista"), "sin_voz": T("sin voz humana")}
        lineas += ["", T("No tomado por orden (inventado por Whisper): {d}", d=" · ".join(f"{nombres.get(m, m)} {n}" for m, n in descartes.items()))]
    pronto = sum(int(x.get("devuelta_pronto") or 0) for x in todas)
    if any("devuelta_pronto" in x for x in todas):
        lineas.append(T("La comprobación temprana devolvió el volumen antes de tiempo (luego sí era el nombre): {n} veces", n=pronto))
    mudas = datos.get("mudas") or []
    if mudas:
        validas = [m for m in mudas if m["pitido"]]
        fantasmas = [m for m in validas if m["fantasma"]]
        lineas += ["", T("Ventanas mudas: {f} órdenes salieron sin que dijeras nada, en {v} ventanas con pitido (de {n})", f=len(fantasmas), v=len(validas),
                         n=len(mudas))]
        for m in fantasmas:
            lineas.append("  " + T("salió: {o}", o=" | ".join(f"«{o}»" for o in m["fantasma"])))
    lineas += ["", T("Por frase:")]
    for f in todas_filas:
        estado = (T("sí") + (f" {f['latencia']:.2f} s" if f["latencia"] is not None else "") + (T(", orden sí") if f["entendida"] else T(", orden no"))
                  if f["detectado"] else T("no"))
        if f.get("en_falso") is not None:
            estado += T(" · bajó en falso {s}", s=_seg(f["en_falso"]))
        if f.get("ia"):
            estado += T(" · la entendería Lina: {r}", r=f["ia"])
        lineas.append(f"  {f['forma']:11} {f['orden']:26} {estado}")
    if trampas:
        n = sum(_n(v) for v in trampas.values())
        lineas += ["", T("Frases trampa: {n} activaciones en {t} frases", n=n, t=len(trampas))]
        for frase, v in trampas.items():
            dudosa = bool(cfg is not None and ML.buscar_activacion(frase, cfg)[0])
            extra = T(" · bajó en falso {s}", s=_seg(v["en_falso"])) if isinstance(v, dict) and v.get("en_falso") is not None else ""
            lineas.append(f"  {'✘' if _n(v) else '✔'} «{frase}»: {_n(v)}" + extra + (T("  (dudosa: tal cual escrita ya se parece al nombre)") if dudosa else ""))
            if _n(v) and isinstance(v, dict) and v.get("transcripcion"):
                lineas.append("      " + T("Whisper oyó: {t}", t=" | ".join(f"«{x['texto']}»" for x in v["transcripcion"])[:200]))
    if any("transcripcion" in f for f in todas_filas):
        lineas += ["", T("Lo que transcribió Whisper en cada frase del guion (guardado con --guardar-transcripcion):")]
        for f in todas_filas:
            trozos = " | ".join(f"«{x['texto']}» ({x['dur']:.1f} s)" for x in f.get("transcripcion", [])) or "—"
            lineas.append(f"  {f['forma']:11} {f['orden']:26} {trozos[:220]}")
            lineas.append("  " + " " * 38 + T("→ orden: {o}", o=" | ".join(f"«{o}»" for o in f.get("oidas", [])) or "—"))
    lineas += ["", T("En vivo: con tu voz, tu micrófono, la cancelación de eco y tu música de verdad. El tiempo se cuenta desde que el detector de voz ve "
                     "que has dejado de hablar (unas décimas después de que acabes de verdad).")]
    return "\n".join(lineas)


def ajustes_en_uso(cfg):
    """Los ajustes del manos libres que cuentan aquí, tal como los tienes puestos ahora (y si silero no se puede cargar, que se diga)."""
    pedido = str(cfg.valores.get("detector_voz", "volumen")).strip().lower()
    detector = pedido
    if pedido == "silero" and not ML.silero_disponible()[0]:
        detector = T("silero pedido, pero no carga: volumen")
    minima = cfg.numero("bajada_voz_minima")
    if minima > 0:
        voz_minima = f"{minima:.3f}"
    else:
        medido = ML.leer_nivel()
        voz_minima = (T("automática: {v} (el 40 % de tu voz)", v=f"{ML.BAJADA_VOZ_RELATIVA * float(medido['voz']):.3f}") if medido
                      else T("automática: {v} (sin medida de tu voz: 3 × sensibilidad)", v=f"{3 * cfg.numero('sensibilidad'):.3f}"))
    try:
        completo = int(AJ.solo_lectura().get("sonido", "volumen_al_escuchar"))
    except Exception:
        completo = 20
    return {"detector_voz": detector, "bajar_al_oir_voz": T("sí") if cfg.si("bajar_al_oir_voz") else T("no"),
            "pista_temprana": T("sí") if cfg.si("pista_temprana") else T("no"), "bajada_provisional": int(cfg.numero("bajada_provisional")),
            "bajada_voz_minima": voz_minima, "volumen_al_escuchar": completo,
            "filtrar_alucinaciones": T("sí") if cfg.si("filtrar_alucinaciones") else T("no"), "pista_ligera": T("sí") if cfg.si("pista_ligera") else T("no")}


# ======================================================================================== el informe
def _seg(x):
    return "—" if x is None else f"{x:.2f} s"


CRITERIO = {"pc": 90.0, "mediana": 1.5, "p90": 2.5}    # los aprobados (2026-11-28): detectado, y nombre→pitido


def condicion_de_criterio(condiciones):
    """La fila con la que se aproxima tu música a tu volumen, en digital: música a 0 dB (o ruido a 0 dB si no hay música)."""
    for clave in ("música +0 dB", "ruido +0 dB"):
        if clave in condiciones:
            return clave
    return None


def criterios(datos, clases):
    """[(qué, valor, ¿cumple?)] de los criterios aprobados. Las activaciones falsas cuentan solo las de trampas reales (las dudosas dicen algo de la
    tolerancia del nombre, no del ruido: se deciden aparte)."""
    salida = []
    clave = condicion_de_criterio(datos["condiciones"])
    if clave:
        r = datos["condiciones"][clave]
        salida.append((T("detectado en «{c}» ≥ 90 %", c=clave), f"{r['pc']} %", r["pc"] is not None and r["pc"] >= CRITERIO["pc"]))
        salida.append((T("mediana nombre→pitido ≤ 1,5 s"), _seg(r["mediana"]), r["mediana"] is not None and r["mediana"] <= CRITERIO["mediana"]))
        salida.append((T("p90 nombre→pitido ≤ 2,5 s"), _seg(r["p90"]), r["p90"] is not None and r["p90"] <= CRITERIO["p90"]))
    reales = sum(n for frase, conds in por_frase((datos.get("detalle") or {}).get("trampas") or {}, clases).items()
                 if clases.get(frase, {}).get("clase") == "real" for n in conds.values())
    salida.append((T("activaciones falsas con trampas reales = 0"), str(reales), reales == 0))
    return salida


def informe(modo, datos, etiqueta, detector="volumen", contexto=None):
    contexto = contexto or {}
    clases = contexto.get("trampas") or {}
    nombre_modo = T("digital") if modo == "digital" else T("acústico")
    lineas = [T("«Oye Lina» · modo {modo} · detector de frases: {detector} · {etiqueta}", modo=nombre_modo, detector=detector, etiqueta=etiqueta)]
    if contexto.get("nivel_voz") is not None:
        lineas.append(T("Voz a {v} (p90 de bloques; {de}) · ruido de sala {r} ({de_r}) · voz baja: la mitad", v=f"{contexto['nivel_voz']:.3f}",
                        de=contexto.get("de_voz", ""), r=f"{contexto['ruido_sala']:.4f}", de_r=contexto.get("de_ruido", "")))
    for voz, motivo in contexto.get("descartadas", []):
        lineas.append(T("Voz descartada: {voz} ({motivo})", voz=voz, motivo=motivo))
    con_bajada = any(r.get("bajada") is not None for r in datos["condiciones"].values())
    lineas += ["", T("Condición                  detectado        nombre→pitido (mediana · p90)   orden entendida")
               + (T("   inicio→bajada") if con_bajada else "")]
    for clave, r in datos["condiciones"].items():
        pc = "—" if r["pc"] is None else f"{r['pc']:5.1f} %"
        lineas.append(f"{clave:26} {r['detectados']:3d}/{r['n']:<3d} {pc}   {_seg(r['mediana'])} · {_seg(r['p90'])}{'':10}{r['entendidas']:3d}/{r['n']}"
                      + (f"   {_seg(r.get('bajada'))}" if con_bajada else ""))
    lineas.append("")
    total_n = sum(v[0] for v in datos["falsas"].values())
    total_m = sum(v[1] for v in datos["falsas"].values())
    detalle = datos.get("detalle") or {}
    cuentas = por_frase(detalle.get("trampas") or {}, clases)
    reales = sum(n for f, c in cuentas.items() if clases.get(f, {}).get("clase") == "real" for n in c.values())
    lineas.append(T("Activaciones falsas con frases trampa: {n} en {m:.0f} minutos", n=total_n, m=total_m)
                  + (T(" · de trampas reales: {r} · de dudosas: {d}", r=reales, d=total_n - reales) if clases and detalle else ""))
    for clave, v in datos["falsas"].items():
        bajadas = (T(" · {b} bajadas de volumen", b=v[3]) if len(v) > 3 and v[3] else "")
        lineas.append(T("  {clave}: {n} de {p} frases trampa ({m:.0f} min)", clave=f"{clave:22}", n=v[0], p=v[2] if len(v) > 2 else "?", m=v[1]) + bajadas)
    if clases and detalle:
        conds = list(datos["falsas"])
        for titulo, clase in ((T("Trampas dudosas (sin fondo, Whisper ya las transcribe con el nombre o algo casi idéntico):"), "dudosa"),
                              (T("Trampas reales (sin fondo no activan):"), "real")):
            lineas += ["", titulo]
            for frase, c in clases.items():
                if c["clase"] != clase:
                    continue
                cuenta = cuentas.get(frase, {})
                fila = " · ".join(f"{k} {cuenta.get(k, 0)}" for k in conds)
                lineas.append(f"  «{frase}» → «{c['limpia'][:60]}»: {sum(cuenta.values())}   ({fila})")
    for clave, d in (datos.get("desglose") or {}).items():
        if not clave.startswith(T("sin fondo")):
            continue
        lineas += ["", T("Desglose de «{clave}»", clave=clave)]
        for campo, titulo in (("voz", T("por voz")), ("velocidad", T("por velocidad")), ("forma", T("por forma"))):
            lineas.append(f"  {titulo}: " + " · ".join(f"{k} {d0}/{n}" for k, (d0, n) in d[campo].items()))
        lineas.append("  " + T("no detectadas: {a} sin trozo (el detector por volumen no lo abrió), {b} con trozo pero sin nombre reconocido en lo transcrito",
                               a=d["fallos"]["sin_trozo"], b=d["fallos"]["sin_nombre"]))
    fallos = [(c, f) for c, fs in (detalle.get("frases") or {}).items() if c.startswith(T("sin fondo")) for f in fs if not f["detectado"]]
    if fallos:
        lineas += ["", T("Lo que transcribió Whisper en las no detectadas sin fondo (audio sintético):")]
        for c, f in fallos[:30]:
            textos = " | ".join(t["texto"] for t in f["trozos"]) or "—"
            lineas.append(f"  [{c}] {f['voz']}@{f['velocidad']} {f['forma']}: «{textos[:140]}»")
    if modo == "digital" and clases:
        lineas += ["", T("Criterios aprobados (en digital, «música +0 dB» solo aproxima tu volumen; decide la medida acústica):")]
        for que, valor, cumple in criterios(datos, clases):
            lineas.append(f"  {'✔' if cumple else '✘'} {que}: {valor}")
    lineas.append("")
    if modo == "digital":
        lineas.append(T("Digital: mide el detector con mezclas hechas por código; el nivel de 0 dB solo se aproxima a tu volumen real. Para decidir pesa más "
                        "la medida acústica."))
    else:
        lineas.append(T("Acústico: pasa por la sala, tu micrófono y la cancelación de eco de verdad, con tu música a tu volumen. Es la que más pesa para "
                        "decidir. El tiempo incluye lo que tarda en empezar a sonar la frase (unas décimas)."))
    return "\n".join(lineas)


def comparar(resultados):
    """Una tabla con las variantes una al lado de otra (las mismas entradas): detectado y nombre→pitido por condición."""
    nombres = [n for n, _ in resultados]
    lineas = [T("Comparación, con las mismas entradas: detectado · mediana nombre→pitido"), "", f"{'':26}" + "".join(f"{n:>26}" for n in nombres)]
    for clave in resultados[0][1]["condiciones"]:
        celdas = []
        for _, d in resultados:
            r = d["condiciones"].get(clave) or {}
            pc = "—" if r.get("pc") is None else f"{r['pc']:.0f} %"
            celdas.append(f"{pc} · {_seg(r.get('mediana'))}")
        lineas.append(f"{clave:26}" + "".join(f"{c:>26}" for c in celdas))
    lineas.append(f"{T('activaciones falsas'):26}" + "".join(f"{sum(v[0] for v in d['falsas'].values()):>26}" for _, d in resultados))
    return "\n".join(lineas)


def guardar(modo, datos, etiqueta, detector, texto, contexto=None):
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    base = RESULTADOS / f"{time.strftime('%Y%m%d-%H%M%S')}-{modo}-{etiqueta}"
    contenido = {"modo": modo, "detector": detector, "etiqueta": etiqueta, "contexto": contexto or {}, **datos}
    if modo != "digital":
        contenido.pop("detalle", None)                        # en acústico nunca se guarda nada de lo que se ha oído
    (base.with_suffix(".json")).write_text(json.dumps(contenido, ensure_ascii=False, indent=1), encoding="utf-8")
    (base.with_suffix(".txt")).write_text(texto + "\n", encoding="utf-8")
    return base.with_suffix(".txt")


# ======================================================================================== la orden
def _valor(argv, opcion):
    for i, a in enumerate(argv):
        if a == opcion and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(opcion + "="):
            return a.split("=", 1)[1]
    return None


def _numero(argv, opcion):
    v = _valor(argv, opcion)
    try:
        return None if v is None else float(v.replace(",", "."))
    except ValueError:
        return None


def alturas(argv, guardado=None):
    """(nivel de voz, de dónde sale, ruido de sala, de dónde sale): la opción, lo que midió  lina manos-libres nivel, o el valor de referencia."""
    guardado = guardado if guardado is not None else ML.leer_nivel()
    voz, ruido_ = _numero(argv, "--nivel-voz"), _numero(argv, "--ruido-sala")
    if voz is not None:
        de_voz = T("dado con --nivel-voz")
    elif guardado:
        voz, de_voz = float(guardado["voz"]), T("medido con lina manos-libres nivel el {dia}", dia=guardado.get("dia", "?"))
    else:
        voz, de_voz = NIVEL_VOZ, T("valor de referencia; mídelo con  lina manos-libres nivel")
    if ruido_ is not None:
        de_ruido = T("dado con --ruido-sala")
    elif guardado:
        ruido_, de_ruido = float(guardado["ruido"]), T("medido con lina manos-libres nivel el {dia}", dia=guardado.get("dia", "?"))
    else:
        ruido_, de_ruido = RUIDO_SALA, T("valor de referencia")
    return voz, de_voz, ruido_, de_ruido


def _whisper(salida):
    """El Whisper de Lina (el mismo modelo y las mismas opciones que el manos libres). → transcribir(audio)."""
    from lina.nucleo import modelos as MODELOS
    from lina.nucleo.asistente import prompt_whisper
    from lina.nucleo.constantes import PROMPT_WHISPER_CARACTERES
    from lina.nucleo import comandos as C
    modelo = MODELOS.cargar_whisper(log=salida)
    pista = prompt_whisper()
    reinicio = C.prompt_reinicio()
    suelto = config_de_medida()

    def transcribir(audio):
        ml = getattr(transcribir, "oyente")                    # el manos libres que lo usa: sus ajustes (pista ligera, filtros) y sus descartes
        cfg = ml.cfg if ml is not None else suelto
        opciones = ML.opciones_whisper(cfg.nombre, pista, PROMPT_WHISPER_CARACTERES, ligera=cfg.si("pista_ligera"), reinicio=reinicio)
        if ml is not None:
            ml.pista_en_uso = opciones["initial_prompt"]
        segmentos, _ = modelo.transcribe(audio, **opciones)
        return ML.texto_de_segmentos(list(segmentos), filtrar=cfg.si("filtrar_alucinaciones"), al_descartar=ml._descartar if ml is not None else None)
    setattr(transcribir, "oyente", None)
    setattr(transcribir, "pista_antigua", pista)                          # la de antes, con tus frases de reinicio: para contar en vivo lo que Whisper repite de ella
    return transcribir


def _atar(transcribir, ml):
    """El Whisper del banco usa los ajustes y apunta los descartes del manos libres que lo usa (como el de Lina)."""
    if hasattr(transcribir, "oyente"):
        transcribir.oyente = ml


def principal(argv, salida=print, entrada=input, cargar_whisper=None, ejecutar=subprocess.run, pactl=ML.pactl, decir=None, voces=None, abrir_micro=None,
              nivel_guardado=None):
    if any(a in ("-h", "--help", "ayuda") for a in argv):
        salida(T(AYUDA))
        return 0
    if argv[:1] == ["borrar"]:
        shutil.rmtree(CARPETA, ignore_errors=True)
        salida(T("Borrado el audio sintético de la prueba ({ruta}).", ruta=CARPETA))
        return 0
    if argv[:1] == ["ia"]:
        from lina.nucleo import probar_oye_ia as PIA
        if len(argv) < 2:
            salida(T("Dime qué informe:  lina probar-voz oye ia ~/.local/state/lina/probar-oye/…-en-vivo-….json"))
            return 2
        for ruta in argv[1:]:                                 # varios: uno detrás de otro, y se para TODO en el primero que no acabe bien
            codigo = PIA.principal_ia(Path(ruta).expanduser(), salida=salida)
            if codigo:
                if len(argv) > 2:
                    salida(T("Me paro aquí: no sigo con los demás informes."))
                return codigo
        return 0
    if argv[:1] == ["salidas"]:
        nombres, predeterminada = salidas(pactl)
        for n in nombres:
            salida(f"{'*' if n == predeterminada else ' '} {n}")
        salida(T("(* = la predeterminada: por esa no puede salir la frase en modo acústico)"))
        return 0
    acustico = "--acustico" in argv
    etiqueta = _valor(argv, "--etiqueta") or "medida"
    cfg = config_de_medida()
    if "--en-vivo" in argv:
        return en_vivo(argv, cfg, etiqueta, salida, entrada, cargar_whisper, ejecutar, pactl, abrir_micro)
    voces = voces if voces is not None else voces_instaladas()
    if not voces:
        salida(T("No tienes ninguna voz de Piper instalada: instala una con  lina voz NOMBRE  y vuelve a probar."))
        return 1
    decir = decir or Piper().decir
    if acustico:
        salida_audio = _valor(argv, "--salida")
        nombres, predeterminada = salidas(pactl)
        if not salida_audio or salida_audio not in nombres:
            salida(T("Dime por qué salida de audio hablo con --salida NOMBRE. Las que hay:  lina probar-voz oye salidas"))
            return 2
        if salida_audio == predeterminada:
            salida(T("Esa es la salida predeterminada: si la frase sale por ahí, la cancelación de eco la borra y no se mide nada. Elige otra."))
            return 2
    salida(T("Preparo las frases con {n} voces de Piper (la primera vez tarda un poco; se guardan para comparar)…", n=len(voces)))
    buenas, descartadas = voces_validas(cfg.nombre, voces, decir)
    for voz, motivo in descartadas:
        salida(T("Voz descartada: {voz} ({motivo})", voz=voz, motivo=motivo))
    if not buenas:
        salida(T("Ninguna voz de Piper sintetiza bien estas frases: no mido."))
        return 1
    variantes = _variantes(argv)
    if variantes is None:
        salida(T("--detector va con volumen, silero o los-dos; --pista, con si, no o las-dos."))
        return 2
    nivel_voz, de_voz, ruido_sala, de_ruido = alturas(argv, nivel_guardado)
    transcribir = (cargar_whisper or _whisper)(salida)
    if "--todas-las-voces" not in argv:                    # una voz cuyo nombre Whisper no entiende ni sin fondo no es referencia
        buenas, mal_entendidas = voces_entendidas(cfg.nombre, buenas, decir, transcribir, cfg, nivel_voz)
        for voz, motivo in mal_entendidas:
            salida(T("Voz descartada: {voz} ({motivo})", voz=voz, motivo=motivo))
        descartadas = descartadas + mal_entendidas
        if not buenas:
            salida(T("Ninguna voz de Piper sintetiza bien estas frases: no mido."))
            return 1
    frases = ensayos(cfg.nombre, buenas, decir, nivel_voz)
    frases_trampa = trampas(buenas, decir, nivel_voz)
    clases = clasificar_trampas(frases_trampa, transcribir, cfg)
    contexto = {"nivel_voz": nivel_voz, "de_voz": de_voz, "ruido_sala": ruido_sala, "de_ruido": de_ruido, "descartadas": descartadas,
                "voces": [nombre_de_voz(v) for v in buenas], "trampas": clases, "todas_las_voces": "--todas-las-voces" in argv}
    resultados = []
    if not acustico:
        solo = _valor(argv, "--solo") == "sin-fondo"
        ruta_musica = _valor(argv, "--musica")
        fondos_ = {} if solo else fondos(buenas, decir, ruta_musica)
        if ruta_musica and not solo and "música" not in fondos_:
            salida(T("No he podido leer la música de {ruta} (¿está ffmpeg?): mido sin ella.", ruta=ruta_musica))
        minutos = float(_valor(argv, "--trampas-min") or TRAMPAS_MIN)
        for detector, pista in variantes:
            salida(T("Mido en digital ({v}): {c} condiciones de {n} frases y {m:.0f} minutos de frases trampa por condición…",
                     v=nombre_variante(detector, pista), c=2 + len(fondos_) * len(NIVELES_DB), n=len(frases), m=minutos))
            resultados.append((detector, pista, medir_digital(transcribir, cfg, frases, frases_trampa, fondos_, minutos, ruido_sala, solo, avance=salida,
                                                              detector=detector, pista=pista, bajada=_valor(argv, "--bajada") in ("si", "sí"))))
        modo = "digital"
    else:
        servicio = Servicio(ejecutar, salida)
        if lina_fuera_del_servicio(servicio.activo()):
            salida(T("Hay una Lina en marcha fuera del servicio: no la toco, y por eso no mido en acústico (se oiría a sí misma)."))
            return 2
        try:
            with _senales_como_interrupcion(), servicio:
                if not ML.pc_suena(pactl):
                    entrada(T("Pon tu música como siempre, a tu volumen de siempre, y pulsa Intro… "))
                for detector, pista in variantes:
                    salida(T("Mido en acústico ({v}): {n} frases y {t} trampas a {vol} volúmenes. No hables mientras tanto (no se guarda nada de lo que "
                             "oiga)…", v=nombre_variante(detector, pista), n=len(frases), t=len(frases_trampa), vol=len(VOLUMENES_ACUSTICO)))
                    resultados.append((detector, pista, medir_acustico(transcribir, cfg, frases, frases_trampa, salida_audio, abrir_micro=abrir_micro,
                                                                       ejecutar=ejecutar, salida=salida, detector=detector, pista=pista)))
        except KeyboardInterrupt:
            salida(T("Medida interrumpida: no guardo nada."))
            return 130
        except Exception as e:
            salida(T("La medida ha fallado ({error}): no guardo nada.", error=f"{type(e).__name__}: {str(e)[:150]}"))
            return 1
        modo = "acústico"
    archivo_modo = "acustico" if acustico else "digital"
    for detector, pista, datos in resultados:
        variante = nombre_variante(detector, pista)
        texto = informe(modo, datos, etiqueta, detector=variante, contexto=contexto)
        salida("\n" + texto)
        ruta = guardar(archivo_modo, datos, etiqueta + ("" if len(resultados) == 1 else "-" + variante.replace(" + ", "-")), variante, texto, contexto)
        salida(T("\nGuardado en {ruta}", ruta=ruta))
    if len(resultados) > 1:
        salida("\n" + comparar([(nombre_variante(d, p), datos) for d, p, datos in resultados]))
    return 0


def en_vivo(argv, cfg, etiqueta, salida, entrada, cargar_whisper=None, ejecutar=subprocess.run, pactl=ML.pactl, abrir_micro=None, pitar=None,
            atenuador=None):
    """`lina probar-voz oye --en-vivo --con-musica|--sin-musica [--trampas]`: dices tú las frases, con tus ajustes de ahora. Para el servicio de Lina
    mientras mide y lo deja como estaba (también si lo interrumpes o falla); el sonido que se baje vuelve siempre."""
    con = "--con-musica" in argv
    if "--con-ia" in argv and "--guardar-transcripcion" not in argv:
        salida(T("--con-ia necesita las órdenes transcritas: añade --guardar-transcripcion."))
        return 2
    if con == ("--sin-musica" in argv):
        salida(T("Dime si es con tu música o sin ella (la referencia):  --con-musica  o  --sin-musica"))
        return 2
    servicio = Servicio(ejecutar, salida)
    if lina_fuera_del_servicio(servicio.activo()):
        salida(T("Hay una Lina en marcha fuera del servicio: no la toco, y por eso no mido en vivo (os oiríais las dos)."))
        return 2
    ajustes = ajustes_en_uso(cfg)
    from lina.nucleo import comandos as C
    frases = frases_en_vivo(cfg.nombre, C.frases_de_reinicio())
    trampas_vivo = list(TRAMPAS) if "--trampas" in argv else []
    salida(T("En vivo, con tus ajustes de ahora: detector_voz = {d} · bajar_al_oir_voz = {b} · pista_temprana = {p}", d=ajustes["detector_voz"],
             b=ajustes["bajar_al_oir_voz"], p=ajustes["pista_temprana"]))
    if ajustes["bajar_al_oir_voz"] == T("sí"):
        salida(T("Bajada: provisional al {bp} % · al oír el nombre, al {ve} % · voz mínima {vm}", bp=ajustes["bajada_provisional"],
                 ve=ajustes["volumen_al_escuchar"], vm=ajustes["bajada_voz_minima"]))
    guardar_tr = "--guardar-transcripcion" in argv
    salida(T("Te iré pidiendo {n} frases, una a una. Las órdenes no se ejecutan, y no se guarda nada de lo que oiga: solo si te ha oído y cuánto ha "
             "tardado.", n=len(frases) + len(trampas_vivo)) if not guardar_tr else
           T("Te iré pidiendo {n} frases, una a una. Las órdenes no se ejecutan. Con --guardar-transcripcion se guarda lo que Whisper transcriba mientras "
             "dices cada frase del guion (solo en ese rato, nunca entre una y otra): no digas ahí nada que no quieras que quede escrito.",
             n=len(frases) + len(trampas_vivo)))
    if atenuador is None:
        from lina.voz import atenuador as ATE
        atenuador = ATE.Atenuador(log=lambda m: None)
    if pitar is None:
        from lina.nucleo import asistente as A
        pitar = A.pitido
    try:
        with _senales_como_interrupcion(), servicio:
            suena = ML.pc_suena(pactl)
            if con and not suena:
                entrada(T("Pon tu música como siempre, a tu volumen de siempre, y pulsa Intro… "))
            elif not con and suena:
                entrada(T("Para la referencia no debería sonar nada: para lo que suena y pulsa Intro… "))
            suena = ML.pc_suena(pactl)
            condicion = (T("con tu música") if suena else T("con música (pero no sonaba nada)")) if con else (T("sin música") if not suena else
                                                                                                           T("sin música (pero algo sonaba)"))
            transcribir = (cargar_whisper or _whisper)(salida)
            entrada(T("Cuando estés listo, pulsa Intro y empiezo… "))
            datos = medir_en_vivo(transcribir, cfg, frases, trampas_vivo, salida=salida, entrada=entrada, abrir_micro=abrir_micro, pitar=pitar,
                                  atenuador=atenuador, guardar_transcripcion=guardar_tr, mudas=MUDAS if "--mudas" in argv else 0)
    except KeyboardInterrupt:
        salida(T("Medida interrumpida: no guardo nada."))
        return 130
    except Exception as e:
        salida(T("La medida ha fallado ({error}): no guardo nada.", error=f"{type(e).__name__}: {str(e)[:150]}"))
        return 1
    finally:
        with contextlib.suppress(Exception):
            atenuador.subir(todos=True)                      # lo que se bajara, vuelve, pase lo que pase
    texto = informe_en_vivo(datos, etiqueta, ajustes, condicion, cfg)
    salida("\n" + texto)
    ruta = guardar("en-vivo", {**datos, "condicion": condicion, "ajustes": ajustes}, etiqueta, ajustes["detector_voz"], texto)
    salida(T("\nGuardado en {ruta}", ruta=ruta))
    if "--con-ia" in argv:                                   # la IA, solo en el entorno aislado de las medidas
        from lina.nucleo import entorno_medida as EM
        return EM.relanzar("probar-voz", ["oye", "ia", str(ruta.with_suffix(".json"))], salida=salida)
    return 0


def _variantes(argv):
    """[(detector, pista)] que pide la orden: --detector volumen|silero|los-dos (de fábrica, volumen) y --pista si|no|las-dos (de fábrica, no)."""
    detector = (_valor(argv, "--detector") or "volumen").lower()
    pista = (_valor(argv, "--pista") or "no").lower()
    detectores = {"volumen": ["volumen"], "silero": ["silero"], "los-dos": ["volumen", "silero"]}.get(detector)
    pistas = {"no": [False], "si": [True], "sí": [True], "las-dos": [False, True]}.get(pista)
    if not detectores or not pistas:
        return None
    return [(d, p) for d in detectores for p in pistas]
