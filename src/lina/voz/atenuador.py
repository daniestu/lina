# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Bajar lo que suena mientras Lina te escucha, como el coche cuando le hablas, y devolverlo a como estaba al terminar.

No toca el volumen general ni silencia nada: baja el volumen de CADA programa que está sonando (la serie, la canción, el juego) a una fracción de lo que tenía
y, al acabar, lo devuelve. Para que nunca se quede bajo (V16, 2026-12-13: caso real, Brave se quedó al 20 % porque al devolverlo su flujo ya no estaba
—pausado, otro vídeo, un anuncio— y PipeWire recuerda el volumen de cada programa por su nombre, así que los flujos nuevos de Brave nacían al 20 %):
  · el volumen original se guarda una sola vez por flujo y por programa, también en disco (~/.local/state/lina/sonido_bajado.json); nunca se toma como
    original un volumen que bajó Lina;
  · al devolver se miran también los flujos pausados, y si el flujo ya no está, se le devuelve el volumen a los flujos del mismo programa que nacieron
    con el volumen bajado;
  · después de devolverlo se lee otra vez y, si no coincide, se reintenta;
  · si el programa ya no suena, queda pendiente: en cuanto vuelve a sonar con el volumen bajado, se le pone el suyo (y también al arrancar Lina);
  · un temporizador lo devuelve solo si la escucha se alarga demasiado;
  · si en medio tocaste tú el volumen de un programa, ese no se toca;
  · si algo falla (sin pactl, un programa que se cierra), no pasa nada: sigue todo como estaba.
Cada bajada y cada devolución se apuntan en el registro con el programa y los porcentajes (solo números)."""
import json
import os
import re
import subprocess
import threading
import time

from lina.nucleo import rutas as RUT

MAX_SEGUNDOS = 60               # una escucha no dura más; pasado esto se devuelve el volumen aunque nadie lo pida
NIVEL_POR_DEFECTO = 20          # % de lo que tenía
TOLERANCIA = 3                  # puntos de % para dar por igual un volumen leído y uno puesto (pactl redondea)
INTENTOS = 3                    # para devolver y comprobar un volumen, y para leer la lista si pactl falla
PAUSA_INTENTO = 0.3
VIGILAR_CADA = 1.5              # segundos entre miradas mientras queda algo pendiente
PENDIENTE_HORAS = 12            # lo pendiente que no vuelve a sonar en este tiempo se olvida
_PROPIOS = {"piper", "lina"}    # programas de Lina (su voz, sus pitidos) que nunca se bajan
FUENTE_ECO = "lina_eco"
_RASTROS_PROPIOS = ("python", "portaudio", "lina")      # los pitidos de Lina salen por PortAudio y PipeWire los llama «ALSA plug-in [python3.13]», sin pid fiable


def pactl(*args, tiempo=4):
    """La salida de pactl, o None si no se pudo (no está, no responde o dio error): no es lo mismo que «no suena nada»."""
    try:
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=tiempo)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def leer_programas(texto, propios=False, parados=False):
    """De la salida de `pactl list sink-inputs`: [{"id", "volumen" (%), "app"}] de los que suenan de verdad (ni de Lina; ni pausados ni silenciados,
    salvo con `parados`, que es para devolver el volumen: un flujo pausado también tiene que recuperarlo)."""
    salida = []
    for bloque in re.split(r"\n(?=Sink Input #)", texto or ""):
        m = re.match(r"\s*Sink Input #(\d+)", bloque)
        if not m or (not parados and (re.search(r"Corked:\s*yes", bloque) or re.search(r"Mute:\s*yes", bloque))):
            continue
        porcentajes = [int(p) for p in re.findall(r"/\s*(\d+)%\s*/", (re.search(r"^\s*Volume:.*$", bloque, re.M) or [""])[0])]
        if not porcentajes:
            continue
        def propiedad(k, bloque=bloque):
            return (re.search(rf'{re.escape(k)}\s*=\s*"([^"]*)"', bloque) or [None, ""])[1]
        binario, pid = os.path.basename(propiedad("application.process.binary")).lower(), propiedad("application.process.id")
        app = propiedad("application.name") or binario
        es_propio = binario in _PROPIOS or pid == str(os.getpid()) or FUENTE_ECO in bloque or any(r in app.lower() for r in _RASTROS_PROPIOS)
        if es_propio != propios:
            continue
        salida.append({"id": m.group(1), "volumen": round(sum(porcentajes) / len(porcentajes)), "app": app})
    return salida


def _cerca(a, b):
    return abs(int(a) - int(b)) <= TOLERANCIA


class Atenuador:
    def __init__(self, nivel=NIVEL_POR_DEFECTO, ejecutar=pactl, archivo=None, log=print, segundos=MAX_SEGUNDOS, dormir=time.sleep, vigilar=True,
                 archivo_antiguo=None):
        self.nivel, self.ejecutar, self.log, self.segundos = max(0, min(100, int(nivel))), ejecutar, log, segundos
        self.archivo = archivo or (RUT.ESTADO / "sonido_bajado.json")          # en disco: sobrevive a un reinicio de Lina, a una caída y al del equipo
        self.archivo_antiguo = archivo_antiguo if archivo_antiguo is not None else (None if archivo else RUT.EJECUCION / "sonido_bajado.json")
        self.dormir, self.vigilar = dormir, vigilar
        self.bajados = {}                       # id del flujo → {"original", "bajado", "app"}
        self.programas = {}                     # programa → {"original", "bajado"}: para sus flujos nuevos, que nacen con el volumen bajado
        self.pendientes = {}                    # programa → {"original", "bajado", "desde"}: no se pudo devolver (ya no sonaba)
        self.duenos = set()                     # quién ha pedido bajarlo (el atajo, el manos libres): se devuelve cuando ya no queda nadie
        self.cerrojo = threading.RLock()
        self.reloj = None
        self.vigia = None

    # ----- leer
    def _lista(self, parados=False):
        """Los programas que suenan (o todos, con `parados`), o None si pactl no responde tras INTENTOS."""
        for intento in range(INTENTOS):
            texto = self.ejecutar("list", "sink-inputs")
            if texto is not None:
                return leer_programas(texto, parados=parados) if parados else leer_programas(texto)
            if intento < INTENTOS - 1:
                self.dormir(PAUSA_INTENTO)
        return None

    # ----- archivo de seguridad
    def _apuntar(self):
        try:
            self.archivo.parent.mkdir(parents=True, exist_ok=True)
            if self.bajados or self.pendientes:
                datos = {"flujos": self.bajados, "programas": self.programas, "pendientes": self.pendientes}
                temporal = self.archivo.with_name(self.archivo.name + ".tmp")
                temporal.write_text(json.dumps(datos), encoding="utf-8")
                os.replace(temporal, self.archivo)
            else:
                self.archivo.unlink(missing_ok=True)
        except OSError:
            pass

    # ----- devolver, comprobándolo
    def _poner(self, ident, valor):
        """Pone el volumen de un flujo y lo comprueba leyéndolo; reintenta si no coincide. True si quedó como se pidió."""
        for intento in range(INTENTOS):
            self.ejecutar("set-sink-input-volume", ident, f"{valor}%")
            ahora = self._lista(parados=True)
            actual = next((p for p in ahora or [] if p["id"] == ident), None)
            if actual is None and ahora is not None:
                return False                                    # el flujo se ha cerrado: no hay nada que comprobar
            if actual is not None and _cerca(actual["volumen"], valor):
                return True
            if intento < INTENTOS - 1:
                self.dormir(PAUSA_INTENTO)
        return False

    def _devolver(self, bajados, programas=None):
        """Devuelve el volumen a lo apuntado: a cada flujo bajado que siga ahí con el volumen que le puso Lina, y a los flujos del mismo programa que
        nacieron con ese volumen bajado (PipeWire recuerda el volumen de cada programa). Lo que has tocado tú no se toca. Lo que no se pudo devolver
        porque el programa ya no suena (o pactl no responde) queda pendiente. Devuelve cuántos flujos devolvió."""
        programas = dict(programas or {})
        for d in bajados.values():
            if d.get("app"):
                programas.setdefault(d["app"], {"original": d["original"], "bajado": d["bajado"]})
        if not bajados and not programas:
            return 0
        ahora = self._lista(parados=True)
        if ahora is None:
            self.log("Sonido: no puedo leer los volúmenes (pactl no responde); queda pendiente devolverlos")
            for app, d in programas.items():
                self._dejar_pendiente(app, d)
            return 0
        por_id = {p["id"]: p for p in ahora}
        devueltos, tocados_por_ti, hechos = 0, set(), set()
        for ident, d in bajados.items():
            actual = por_id.get(ident)
            if actual is None or (d.get("app") and actual["app"] != d["app"]):
                continue
            if not _cerca(actual["volumen"], d["bajado"]):
                tocados_por_ti.add(d.get("app") or "")
                self.log(f"Sonido: {d.get('app') or 'un programa'} está al {actual['volumen']} % (lo has cambiado tú): no lo toco")
                continue
            if self._poner(ident, d["original"]):
                devueltos += 1
                hechos.add(d.get("app") or "")
                self.log(f"Sonido: devuelvo {d.get('app') or 'un programa'} {actual['volumen']} % → {d['original']} % (comprobado)")
            else:
                self.log(f"Sonido: no he podido devolver {d.get('app') or 'un programa'} a {d['original']} % tras {INTENTOS} intentos")
        for app, d in programas.items():
            nuevos = [p for p in ahora if p["app"] == app and p["id"] not in bajados and _cerca(p["volumen"], d["bajado"])]
            for p in nuevos:                                     # un flujo nuevo del mismo programa, nacido con el volumen bajado
                if self._poner(p["id"], d["original"]):
                    devueltos += 1
                    hechos.add(app)
                    self.log(f"Sonido: {app} abrió otro flujo con el volumen bajado; lo pongo {p['volumen']} % → {d['original']} % (comprobado)")
            otros = [p for p in ahora if p["app"] == app and not _cerca(p["volumen"], d["bajado"])]
            if app in hechos or app in tocados_por_ti:
                self.pendientes.pop(app, None)
            elif otros:
                self.pendientes.pop(app, None)                   # suena con otro volumen: ya no es el que puso Lina
            else:
                self._dejar_pendiente(app, d)
        return devueltos

    def _dejar_pendiente(self, app, d):
        if not app:
            return
        if app not in self.pendientes:
            self.log(f"Sonido: {app} ya no suena; le devolveré {d['original']} % en cuanto vuelva a sonar (PipeWire recuerda el {d['bajado']} %)")
        anterior = self.pendientes.get(app) or {}
        self.pendientes[app] = {"original": d["original"], "bajado": d["bajado"], "desde": d.get("desde") or anterior.get("desde") or time.time()}
        self._vigilar()

    def _vigilar(self):
        if not self.vigilar or (self.vigia and self.vigia.is_alive()):
            return
        self.vigia = threading.Thread(target=self._bucle_vigia, daemon=True)
        self.vigia.start()

    def _bucle_vigia(self):
        while True:
            self.dormir(VIGILAR_CADA)
            with self.cerrojo:
                if not self.revisar_pendientes():
                    return

    def revisar_pendientes(self):
        """Lo pendiente que vuelve a sonar con el volumen que puso Lina recupera el suyo. True si sigue quedando algo pendiente."""
        with self.cerrojo:
            if not self.pendientes:
                return False
            antes = json.dumps(self.pendientes, sort_keys=True)
            limite = time.time() - PENDIENTE_HORAS * 3600
            for app in [a for a, d in self.pendientes.items() if float(d.get("desde") or 0) < limite]:
                self.pendientes.pop(app, None)
                self.log(f"Sonido: {app} no ha vuelto a sonar en {PENDIENTE_HORAS} h; dejo de vigilarlo")
            if self.bajados:                                     # mientras escucha, se devuelve al subir
                return bool(self.pendientes)
            ahora = self._lista(parados=True)
            if ahora is None:
                return bool(self.pendientes)
            for app, d in list(self.pendientes.items()):
                suyos = [p for p in ahora if p["app"] == app]
                if not suyos:
                    continue
                bajos = [p for p in suyos if _cerca(p["volumen"], d["bajado"])]
                for p in bajos:
                    if self._poner(p["id"], d["original"]):
                        self.log(f"Sonido: {app} ha vuelto a sonar con el volumen bajado; lo pongo {p['volumen']} % → {d['original']} % (comprobado)")
                if not bajos or all(_cerca(p["volumen"], d["original"]) for p in (self._lista(parados=True) or []) if p["app"] == app):
                    self.pendientes.pop(app, None)
            if json.dumps(self.pendientes, sort_keys=True) != antes:     # V17: solo si algo cambió (antes se reescribía el archivo cada 1,5 s)
                self._apuntar()
            return bool(self.pendientes)

    def arreglar_propios(self):
        """PipeWire recuerda el volumen de cada programa por su nombre: si alguna vez se bajó el sonido de Lina (sus pitidos), los siguientes saldrían igual de
        bajos. Se pone a 100 % el de Lina si lo encuentra más bajo. Devuelve cuántos tocó."""
        n = 0
        for p in leer_programas(self.ejecutar("list", "sink-inputs") or "", propios=True):
            if p["volumen"] < 100 and "python" in p["app"].lower():
                self.ejecutar("set-sink-input-volume", p["id"], "100%")
                n += 1
        if n:
            self.log("Sonido: devuelvo a su volumen normal los pitidos de Lina")
        return n

    # ----- uso
    def bajar(self, dueno="atajo", nivel=None):
        """Baja lo que suena, al `nivel` dado (o al de siempre, `self.nivel`), en % de lo que tenía cada programa. Se puede llamar varias veces: si ya
        está bajado y se pide un nivel más bajo (V6: de la bajada provisional al oír una voz, a la de siempre al oír el nombre), lo baja más; nunca
        lo sube. Lo que ya bajó Lina no se vuelve a «bajar» ni se toma como original: si un programa pendiente suena con el volumen que le puso Lina,
        su original es el apuntado."""
        nivel = self.nivel if nivel is None else max(0, min(100, int(nivel)))
        with self.cerrojo:
            self.duenos.add(dueno)
            if self.bajados:
                self._ahondar(nivel)
                return len(self.bajados)
            self.nivel_actual = nivel
            for p in self._lista() or []:
                original = p["volumen"]
                pendiente = self.pendientes.get(p["app"])
                if pendiente and _cerca(original, pendiente["bajado"]):
                    original = pendiente["original"]             # seguía con el volumen que le puso Lina: el suyo es el apuntado
                    self.log(f"Sonido: {p['app']} seguía al {p['volumen']} % que le puso Lina; su volumen es {original} %")
                bajado = max(0, round(original * nivel / 100))
                if bajado >= p["volumen"]:
                    if pendiente:                                # ya está tan bajo como se bajaría: se apunta para devolverlo al subir
                        self.bajados[p["id"]] = {"original": original, "bajado": p["volumen"], "app": p["app"]}
                        self.programas.setdefault(p["app"], {"original": original, "bajado": p["volumen"]})
                    continue
                self.ejecutar("set-sink-input-volume", p["id"], f"{bajado}%")
                self.bajados[p["id"]] = {"original": original, "bajado": bajado, "app": p["app"]}
                self.programas.setdefault(p["app"], {"original": original, "bajado": bajado})
                self.log(f"Sonido: bajo {p['app'] or 'un programa'} {p['volumen']} % → {bajado} %")
            for app in {d["app"] for d in self.bajados.values()}:
                self.pendientes.pop(app, None)                   # ahora se devuelve al subir
            self._apuntar()
            if self.bajados:
                self.log(f"Sonido: bajo lo que suena mientras te escucho ({', '.join(sorted({d['app'] for d in self.bajados.values() if d['app']})) or 'programas'})")
                if self.reloj:
                    self.reloj.cancel()
                self.reloj = threading.Timer(self.segundos, self.subir, kwargs={"todos": True})
                self.reloj.daemon = True
                self.reloj.start()
            return len(self.bajados)

    def _ahondar(self, nivel):
        """Lo ya bajado, más bajo (si `nivel` es menor que el de ahora), a partir de lo que tenía cada programa antes de bajarlo."""
        if nivel >= getattr(self, "nivel_actual", 100):
            return
        ahora = {p["id"]: p for p in self._lista() or []}
        for ident, d in self.bajados.items():
            actual = ahora.get(ident)
            if actual is None or not _cerca(actual["volumen"], d["bajado"]):
                continue                                   # ya no está, o has tocado tú su volumen: no se toca
            nuevo = max(0, round(d["original"] * nivel / 100))
            if nuevo < d["bajado"]:
                self.ejecutar("set-sink-input-volume", ident, f"{nuevo}%")
                self.log(f"Sonido: bajo más {d.get('app') or 'un programa'} {d['bajado']} % → {nuevo} %")
                d["bajado"] = nuevo
                if d.get("app") in self.programas:
                    self.programas[d["app"]]["bajado"] = nuevo
        self.nivel_actual = nivel
        self._apuntar()

    def subir(self, dueno="atajo", todos=False):
        """Devuelve el volumen cuando ya nadie lo necesita bajo (o ya, si `todos`)."""
        with self.cerrojo:
            self.duenos.discard(dueno)
            if todos:
                self.duenos.clear()
            if self.duenos or not self.bajados:
                return 0
            bajados, programas, self.bajados, self.programas = self.bajados, self.programas, {}, {}
            if self.reloj:
                self.reloj.cancel()
                self.reloj = None
            n = self._devolver(bajados, programas)
            self.arreglar_propios()
            self._apuntar()
            if n:
                self.log("Sonido: devuelto a como estaba")
            return n

    def recuperar(self):
        """Al arrancar: si Lina se cerró (o se cayó) con el sonido bajado, o quedó algo pendiente de devolver, lo devuelve; lo que no suena ahora queda
        pendiente y se vigila."""
        self.arreglar_propios()
        bajados, programas, pendientes = {}, {}, {}
        for archivo in [a for a in (self.archivo_antiguo, self.archivo) if a]:
            try:
                datos = json.loads(archivo.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(datos, dict):
                continue
            if "flujos" not in datos and "pendientes" not in datos:          # el formato de antes: solo los flujos
                datos = {"flujos": datos}
            def validos(d):
                return {k: v for k, v in (d or {}).items() if isinstance(v, dict) and {"original", "bajado"} <= set(v)}
            bajados.update(validos(datos.get("flujos")))
            programas.update(validos(datos.get("programas")))
            pendientes.update(validos(datos.get("pendientes")))
            if archivo is self.archivo_antiguo and archivo is not None:
                archivo.unlink(missing_ok=True)
        if not (bajados or programas or pendientes):
            return 0
        with self.cerrojo:
            for app, d in pendientes.items():
                programas.setdefault(app, d)
            n = self._devolver(bajados, programas)
            self._apuntar()
        if n:
            self.log("Sonido: Lina se cerró con el volumen bajado; lo devuelvo a como estaba")
        return n


_compartido: list = []
_cerrojo_compartido = threading.Lock()


def compartido(log=print):
    """El atenuador de Lina: uno solo para bajar, subir y recuperar al arrancar, para que lo pendiente de devolver lo sepan todos."""
    with _cerrojo_compartido:
        if not _compartido:
            _compartido.append(Atenuador(log=log))
        return _compartido[0]
