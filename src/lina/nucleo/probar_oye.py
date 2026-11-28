# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""`lina probar-voz oye` (V6): ¿cuántas veces no se entera el manos libres de «Oye Lina» con música o ruido, y cuánto tarda en avisar?

Sin tu voz: las frases las dicen las voces de Piper que tengas instaladas, a varias velocidades. Sin IA ni red. No cambia ningún ajuste ni la
cancelación de eco, y no ejecuta ninguna orden: lo que entiende se apunta y nada más.

- **Digital** (de fábrica): cada frase se mezcla con un fondo (tu música, si das un archivo con --musica; ruido generado; una «tele» hecha con otras
  voces de Piper) a varios niveles de voz sobre fondo, y pasa en bloques de 30 ms por el mismo manos libres de Lina, con el mismo Whisper y las
  mismas opciones. El reloj va con el audio, más lo que tarda Whisper de verdad. Mide el detector, no la sala ni el micrófono.
- **Acústico** (--acustico --salida NOMBRE): las frases salen por una salida de audio que NO es la predeterminada (por ejemplo, los altavoces del
  monitor), mientras tu música suena como siempre; Lina escucha con tu micrófono de siempre. Así pasan por la sala, el micrófono y la cancelación de
  eco de verdad. Para el servicio de Lina mientras mide (si no, se oiría a sí misma y bajaría la música) y lo vuelve a arrancar al terminar, también
  si algo falla; si no estaba en marcha, lo deja parado. Lo que oye el micrófono no se guarda ni se escribe en ningún sitio: solo se cuentan pitidos.

Lo sintético se guarda en ~/.cache/lina/probar-oye para que «antes» y «después» usen exactamente las mismas entradas (`lina probar-voz oye borrar` lo
quita). Los resultados, solo números, en ~/.local/state/lina/probar-oye.
"""
import contextlib
import hashlib
import json
import random
import shutil
import signal
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np

from lina.nucleo import ajustes as AJ
from lina.nucleo import rutas as RUT
from lina.nucleo.idioma import N_, T
from lina.voz import manos_libres as ML

CARPETA = RUT.CACHE / "probar-oye"                 # solo audio sintético (nunca tu voz)
RESULTADOS = RUT.ESTADO / "probar-oye"             # solo números
F = ML.FRECUENCIA
BLOQUE = ML.BLOQUE
NIVELES_DB = (20, 10, 5, 0, -5)                    # voz sobre fondo
VELOCIDADES = (0.9, 1.0, 1.15)                     # length_scale de Piper: más alto = más despacio
NIVEL_VOZ = 0.05                                   # RMS de la voz en «el micrófono» (con  lina manos-libres nivel  ves la tuya)
POR_CONDICION = 24                                 # frases con el nombre por cada fondo y nivel
ANTES_S, DESPUES_S = 2.0, 16.0                     # fondo antes de la frase y después (16 s: lo que tarda en cerrarse un trozo que no se calla)
HUECO_DOS_TIEMPOS = 1.0                            # silencio entre «Oye Lina» y la orden cuando se dice en dos tiempos
TRAMPAS_MIN = 10                                   # minutos de frases trampa por fondo y nivel (3 fondos × 2 niveles = 1 hora)
NIVELES_TRAMPA_DB = (10, 0)
CADA_TRAMPA_S = 15.0
VOLUMENES_ACUSTICO = (0.35, 0.6, 1.0)              # volumen de la salida por la que habla Piper, en modo acústico
ESPERA_ACUSTICO_S = 8.0                            # tras cada frase, lo que se espera al pitido y a la orden
SEMILLA = 2026

ORDENES = ("pon música", "sube el volumen", "qué hora es", "abre el navegador", "para la música", "baja el volumen")
# Frases sin el nombre, que se parecen a él o empiezan igual: ninguna debe activar a Lina
TRAMPAS = ("Elena, ven un momento", "oye, la línea está ocupada", "limpia la mesa, por favor", "oye, mira esto", "la niña ya está dormida",
           "esa lima no corta nada", "Lena ya ha llegado a casa", "oye, tráeme un vaso de agua", "la cena está lista", "línea dos, por favor",
           "me llamo Celina", "oye, ¿qué hora es?")
TELE = ("Buenas noches, estas son las noticias de la tarde.", "El tiempo para mañana trae lluvias en el norte y sol en el resto.",
        "En deportes, el partido terminó con empate en el último minuto.", "Y ahora, la receta del día: un guiso de lentejas con verduras.",
        "Los mercados han cerrado la semana con pocas variaciones.", "Seguimos después de la publicidad, no se vayan.")

AYUDA = N_("""lina probar-voz oye [--musica RUTA] [--etiqueta NOMBRE] [--trampas-min N]
    Mide cuántas veces no se entera el manos libres de «Oye Lina» con música, ruido o una tele de fondo, y cuánto tarda en avisar. Las frases las dice
    Piper (nunca tu voz); sin IA ni red; no cambia ningún ajuste ni ejecuta órdenes. --musica: un archivo tuyo de música para el fondo (no sale del
    equipo ni se guarda mezclado). --etiqueta: el nombre con que se guarda el resultado («antes», «despues»…).
lina probar-voz oye --acustico --salida NOMBRE [--etiqueta NOMBRE]
    Igual, pero las frases salen por la salida de audio NOMBRE (una que no sea la predeterminada) mientras suena tu música, y escucha tu micrófono de
    siempre. Para el servicio de Lina mientras mide y lo vuelve a arrancar. Lo que oye el micrófono no se guarda.
lina probar-voz oye salidas      las salidas de audio que hay (y cuál es la predeterminada)
lina probar-voz oye borrar       borra el audio sintético guardado para comparar""")


# ======================================================================================== el audio
def rms(x):
    x = np.asarray(x, dtype=np.float32)
    return float(np.sqrt(np.mean(x * x))) if len(x) else 0.0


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
    n = len(audio) // BLOQUE
    if n == 0:
        return audio
    niveles = np.array([rms(audio[i * BLOQUE:(i + 1) * BLOQUE]) for i in range(n)])
    altos = np.nonzero(niveles >= max(niveles.max() * relativo, 1e-6))[0]
    if not len(altos):
        return audio[:0]
    return audio[altos[0] * BLOQUE:(altos[-1] + 1) * BLOQUE]


def al_nivel(audio, nivel=NIVEL_VOZ):
    r = rms(audio)
    return (np.asarray(audio, dtype=np.float32) * (nivel / r)).astype(np.float32) if r > 0 else np.asarray(audio, dtype=np.float32)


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


def mezclar(voz, fondo, inicio, snr_db):
    """`fondo` con `voz` encima a partir de `inicio` (muestras), y el fondo a la altura que da `snr_db` de voz sobre fondo, medido donde suena la voz.
    `snr_db` None: sin fondo (solo la voz sobre silencio)."""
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
    return np.clip(salida, -1.0, 1.0)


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


# ======================================================================================== qué se dice
def ensayos(nombre, voces, decir, semilla=SEMILLA):
    """Las frases con el nombre: [{forma, orden, audio, fin_nombre (s desde el principio del audio), voz}]. Mitad de una frase («Oye Lina, pon música»)
    y mitad en dos tiempos («Oye Lina» … «pon música»). El nombre se dice aparte y se pega, así se sabe cuándo acaba."""
    azar = random.Random(semilla)
    combinaciones = [(v, e, o, forma) for v in voces for e in VELOCIDADES for o in ORDENES for forma in ("una_frase", "dos_tiempos")]
    azar.shuffle(combinaciones)
    salida = []
    for (modelo, locutor), escala, orden, forma in combinaciones[:POR_CONDICION]:
        llamada = recortar(decir(f"Oye {nombre.capitalize()}.", modelo, locutor, escala))
        resto = recortar(decir(orden.capitalize() + ".", modelo, locutor, escala))
        hueco = np.zeros(int((0.12 if forma == "una_frase" else HUECO_DOS_TIEMPOS) * F), dtype=np.float32)
        audio = al_nivel(np.concatenate([llamada, hueco, resto]))
        salida.append({"forma": forma, "orden": orden, "audio": audio, "fin_nombre": len(llamada) / F,
                       "voz": f"{Path(modelo).stem}{'' if locutor is None else '#' + str(locutor)}@{escala}"})
    return salida


def trampas(voces, decir):
    """Las frases trampa, cada una con una voz distinta: [audio]."""
    return [al_nivel(recortar(decir(t, *voces[i % len(voces)], 1.0))) for i, t in enumerate(TRAMPAS)]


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

    def __init__(self):
        self.ordenes = []

    def atender_manos_libres(self, texto):
        self.ordenes.append(texto)

    def en_juego(self):
        return False

    def _bajar_sonido(self, dueno=""):
        pass

    def _subir_sonido(self, dueno=""):
        pass


def config_de_medida(cfg=None):
    """Tus ajustes del manos libres (nombre, otros nombres, prefijos, parecido, sensibilidad), solo leídos y con «activo» a sí en memoria: el banco
    nunca escribe tu config.toml."""
    cfg = cfg or ML.Config(ajustes=AJ.solo_lectura())
    cfg.valores["activo"] = "si"
    cfg.recargar_si_cambio = lambda: False
    return cfg


def oyente(transcribir, cfg, reloj, pitidos, asistente=None):
    """Un ManosLibres de verdad, con su detector de frases de siempre, pero sin micrófono, sin pitidos ni cambios de volumen reales."""
    a = asistente or _AsistenteDeMedida()
    ml = ML.ManosLibres(a, transcribir, log=lambda m: None, pitido=lambda f: pitidos.append((f, reloj())), reloj=reloj, cfg=cfg,
                        pactl=lambda *x, **k: "")
    ml._sonido_en_espera_de_orden = lambda: None              # el volumen no se toca (y sin hilos de temporizador)
    ml._suena_algo = lambda: False
    ml.t_config = float("inf")
    return ml, a


def pasar(audio, transcribir, cfg, parar_al_activar=True):
    """El audio por el manos libres, en bloques de 30 ms, con el reloj del audio más lo que tarda Whisper. → (pitidos [(frecuencia, s)], órdenes)."""
    tiempo = {"audio": 0.0, "whisper": 0.0}
    pitidos = []

    def reloj():
        return tiempo["audio"] + tiempo["whisper"]

    def medido(x):
        t0 = time.perf_counter()
        try:
            return transcribir(x)
        finally:
            tiempo["whisper"] += time.perf_counter() - t0
    ml, a = oyente(medido, cfg, reloj, pitidos)
    for i in range(0, len(audio) - BLOQUE + 1, BLOQUE):
        tiempo["audio"] = (i + BLOQUE) / F
        ml.procesar_bloque(audio[i:i + BLOQUE])
        if parar_al_activar and a.ordenes:
            break
    return pitidos, a.ordenes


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
    return {"n": n, "detectados": len(det), "pc": round(100 * len(det) / n, 1) if n else None, "mediana": _mediana(lat), "p90": _p90(lat),
            "entendidas": sum(1 for f in filas if f["entendida"])}


def medir_digital(transcribir, cfg, frases, trampas_audio, fondos_, minutos_trampa=TRAMPAS_MIN, avance=lambda t: None, semilla=SEMILLA):
    """→ {"condiciones": {"fondo nivel": resumen}, "falsas": {"fondo nivel": (activaciones, minutos)}}."""
    azar = random.Random(semilla)
    condiciones, falsas = {}, {}
    planes = [("sin fondo", None, None)] + [(nombre, f, db) for nombre, f in fondos_.items() for db in NIVELES_DB]
    for nombre, fondo, db in planes:
        filas = []
        for e in frases:
            inicio = int(ANTES_S * F)
            n = inicio + len(e["audio"]) + int(DESPUES_S * F)
            base = trozo(fondo, azar.randrange(len(fondo)), n) if fondo is not None else np.zeros(n, dtype=np.float32)
            pitidos, ordenes = pasar(mezclar(e["audio"], base, inicio, db), transcribir, cfg)
            fin_nombre = ANTES_S + e["fin_nombre"]
            activa = [t for f, t in pitidos if f == 1000 and t >= ANTES_S]
            filas.append({"detectado": bool(activa), "latencia": (round(activa[0] - fin_nombre, 3) if activa else None),
                          "entendida": orden_entendida(e["orden"], ordenes), "forma": e["forma"]})
        clave = nombre if db is None else f"{nombre} {db:+d} dB"
        condiciones[clave] = resumen(filas)
        avance(T("  {clave}: {d} de {n}", clave=clave, d=condiciones[clave]["detectados"], n=condiciones[clave]["n"]))
    for nombre, fondo in fondos_.items():
        for db in NIVELES_TRAMPA_DB:
            n = int(minutos_trampa * 60 * F)
            mezcla = np.zeros(n, dtype=np.float32)
            t, i = 3.0, 0
            while (t + 6) * F < n:
                voz = trampas_audio[i % len(trampas_audio)]
                inicio = int(t * F)
                mezcla[inicio:inicio + len(voz)] += voz[:max(0, n - inicio)]
                t, i = t + CADA_TRAMPA_S, i + 1
            pista = trozo(fondo, azar.randrange(len(fondo)), n) * (NIVEL_VOZ / (10 ** (db / 20)))
            pitidos, _ = pasar(np.clip(mezcla + pista, -1, 1), transcribir, cfg, parar_al_activar=False)
            falsas[f"{nombre} {db:+d} dB"] = (sum(1 for f, _ in pitidos if f == 1000), minutos_trampa)
            avance(T("  trampas, {clave}: {n} activaciones", clave=f"{nombre} {db:+d} dB", n=falsas[f"{nombre} {db:+d} dB"][0]))
    return {"condiciones": condiciones, "falsas": falsas}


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


def medir_acustico(transcribir, cfg, frases, trampas_audio, salida_audio, abrir_micro=None, ejecutar=subprocess.run, reloj=time.time, salida=print,
                   semilla=SEMILLA):
    """Con el micrófono de verdad (el predeterminado, sea cual sea) y las frases por `salida_audio`. → {"condiciones", "falsas"} como en digital,
    por volumen de la frase. Nada de lo que llega del micrófono se guarda."""
    import queue
    cola: queue.Queue = queue.Queue(maxsize=2000)
    pitidos: list = []
    ml, a = oyente(transcribir, cfg, reloj, pitidos)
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
    plan = [("frase", e, v) for e in frases for v in VOLUMENES_ACUSTICO] + [("trampa", t, v) for t in trampas_audio for v in VOLUMENES_ACUSTICO]
    azar.shuffle(plan)
    filas = {v: [] for v in VOLUMENES_ACUSTICO}
    falsas = {v: 0 for v in VOLUMENES_ACUSTICO}
    temporal = CARPETA / "acustico"
    hilo = threading.Thread(target=trabajar, daemon=True)
    with abrir_micro(lambda b: cola.put_nowait(b) if not cola.full() else None):
        hilo.start()
        try:
            for k, (tipo, cosa, volumen) in enumerate(plan, 1):
                audio = cosa["audio"] if tipo == "frase" else cosa
                ruta = temporal / f"{hashlib.sha256(audio.tobytes()).hexdigest()[:16]}.wav"
                if not ruta.exists():
                    escribir_wav(ruta, audio)
                ml.modo, a.ordenes[:] = None, []
                antes = len(pitidos)
                t0 = reloj()
                reproducir(ruta, salida_audio, volumen, ejecutar)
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
    minutos = len(trampas_audio) * (ESPERA_ACUSTICO_S + 3) / 60
    return {"condiciones": {f"volumen {v:.2f}": resumen(f) for v, f in filas.items()},
            "falsas": {f"volumen {v:.2f}": (n, round(minutos, 1)) for v, n in falsas.items()}}


# ======================================================================================== el informe
def _seg(x):
    return "—" if x is None else f"{x:.2f} s"


def informe(modo, datos, etiqueta, detector="volumen"):
    nombre_modo = T("digital") if modo == "digital" else T("acústico")
    lineas = [T("«Oye Lina» · modo {modo} · detector de frases: {detector} · {etiqueta}", modo=nombre_modo, detector=detector, etiqueta=etiqueta), ""]
    lineas.append(T("Condición                  detectado        nombre→pitido (mediana · p90)   orden entendida"))
    for clave, r in datos["condiciones"].items():
        pc = "—" if r["pc"] is None else f"{r['pc']:5.1f} %"
        lineas.append(f"{clave:26} {r['detectados']:3d}/{r['n']:<3d} {pc}   {_seg(r['mediana'])} · {_seg(r['p90'])}{'':10}{r['entendidas']:3d}/{r['n']}")
    lineas.append("")
    total_n = sum(n for n, _ in datos["falsas"].values())
    total_m = sum(m for _, m in datos["falsas"].values())
    lineas.append(T("Activaciones falsas con frases trampa: {n} en {m:.0f} minutos", n=total_n, m=total_m))
    for clave, (n, minutos) in datos["falsas"].items():
        lineas.append(f"  {clave:24} {n}  ({minutos:.0f} min)")
    lineas.append("")
    if modo == "digital":
        lineas.append(T("Digital: mide el detector con mezclas hechas por código; el nivel de 0 dB solo se aproxima a tu volumen real. Para decidir pesa más "
                        "la medida acústica."))
    else:
        lineas.append(T("Acústico: pasa por la sala, tu micrófono y la cancelación de eco de verdad, con tu música a tu volumen. Es la que más pesa para "
                        "decidir. El tiempo incluye lo que tarda en empezar a sonar la frase (unas décimas)."))
    return "\n".join(lineas)


def guardar(modo, datos, etiqueta, detector, texto):
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    base = RESULTADOS / f"{time.strftime('%Y%m%d-%H%M%S')}-{modo}-{etiqueta}"
    (base.with_suffix(".json")).write_text(json.dumps({"modo": modo, "detector": detector, "etiqueta": etiqueta, **datos}, ensure_ascii=False, indent=1),
                                           encoding="utf-8")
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


def _whisper(salida):
    """El Whisper de Lina (el mismo modelo y las mismas opciones que el manos libres). → transcribir(audio)."""
    from lina.nucleo import modelos as MODELOS
    from lina.nucleo.asistente import prompt_whisper
    from lina.nucleo.constantes import PROMPT_WHISPER_CARACTERES
    modelo = MODELOS.cargar_whisper(log=salida)
    opciones = ML.opciones_whisper(config_de_medida().nombre, prompt_whisper(), PROMPT_WHISPER_CARACTERES)

    def transcribir(audio):
        segmentos, _ = modelo.transcribe(audio, **opciones)
        return " ".join(s.text for s in segmentos).strip()
    return transcribir


def principal(argv, salida=print, entrada=input, cargar_whisper=None, ejecutar=subprocess.run, pactl=ML.pactl, decir=None, voces=None, abrir_micro=None):
    if any(a in ("-h", "--help", "ayuda") for a in argv):
        salida(T(AYUDA))
        return 0
    if argv[:1] == ["borrar"]:
        shutil.rmtree(CARPETA, ignore_errors=True)
        salida(T("Borrado el audio sintético de la prueba ({ruta}).", ruta=CARPETA))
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
    frases = ensayos(cfg.nombre, voces, decir)
    trampas_audio = trampas(voces, decir)
    transcribir = (cargar_whisper or _whisper)(salida)
    if not acustico:
        ruta_musica = _valor(argv, "--musica")
        fondos_ = fondos(voces, decir, ruta_musica)
        if ruta_musica and "música" not in fondos_:
            salida(T("No he podido leer la música de {ruta} (¿está ffmpeg?): mido sin ella.", ruta=ruta_musica))
        minutos = float(_valor(argv, "--trampas-min") or TRAMPAS_MIN)
        salida(T("Mido en digital: {c} condiciones de {n} frases y {m:.0f} minutos de frases trampa por fondo y nivel…", c=1 + len(fondos_) * len(NIVELES_DB),
                 n=len(frases), m=minutos))
        datos = medir_digital(transcribir, cfg, frases, trampas_audio, fondos_, minutos, avance=salida)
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
                salida(T("Mido en acústico: {n} frases y {t} trampas a {v} volúmenes. No hables mientras tanto (no se guarda nada de lo que oiga)…",
                         n=len(frases), t=len(trampas_audio), v=len(VOLUMENES_ACUSTICO)))
                datos = medir_acustico(transcribir, cfg, frases, trampas_audio, salida_audio, abrir_micro=abrir_micro, ejecutar=ejecutar, salida=salida)
        except KeyboardInterrupt:
            salida(T("Medida interrumpida: no guardo nada."))
            return 130
        except Exception as e:
            salida(T("La medida ha fallado ({error}): no guardo nada.", error=f"{type(e).__name__}: {str(e)[:150]}"))
            return 1
        modo = "acústico"
    texto = informe(modo, datos, etiqueta)
    salida("\n" + texto)
    ruta = guardar("acustico" if acustico else "digital", datos, etiqueta, "volumen", texto)
    salida(T("\nGuardado en {ruta}", ruta=ruta))
    return 0
