# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""`lina doctor`: comprueba que todo lo que Lina necesita está en su sitio y, si no, dice qué falta y el comando que lo arregla.

Solo lee: no cambia nada ni instala nada. `--red` además prueba la conexión y la clave de Gemini. `--informe` imprime lo mismo sin datos
personales (carpeta personal, usuario, nombre del equipo, claves, correos, direcciones IP) para pegarlo en una incidencia.
"""
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

from lina import __version__
from lina.escritorio import atajo as ATAJO
from lina.escritorio import sesion as SES
from lina.nucleo import ajustes as AJ
from lina.nucleo import bienvenida as BIEN
from lina.nucleo import claves as CL
from lina.nucleo import modelos as MOD
from lina.nucleo import plataforma as PL
from lina.nucleo import rutas as RUT
from lina.nucleo.idioma import T

OK, AVISO, MAL = "ok", "aviso", "mal"
SIMBOLO = {OK: "✔", AVISO: "!", MAL: "✘"}


def estado_servicio(salida_de_systemctl):
    """`systemctl is-active` habla en inglés (active, inactive, failed, activating…): 'activo' si funciona; si no, lo que dijo, o 'inactivo'."""
    t = (salida_de_systemctl or "").strip()
    return "activo" if t == "active" else (t or "inactivo")


class Sondas:
    """Todo lo que se mira del equipo, en un sitio, para poder sustituirlo en las pruebas."""

    def sistema(self):
        return PL.detectar()

    def python(self):
        return sys.version_info[:3]

    def python_origen(self):
        """(«uv» o «sistema», ¿hay uv?): el Python del sistema se rompe bajo Lina cuando la distribución lo sube de versión."""
        import shutil
        return ("uv" if "/uv/python/" in sys.base_prefix else "sistema"), bool(shutil.which("uv"))

    def base_que_falta(self):
        return PL.faltan(PL.PAQUETES_BASE)

    def audio(self):
        return PL.detectar_audio()

    def escritorio(self):
        """(nombre del escritorio y sesión, capacidades {ventana, captura, portapapeles: (método|None, nota)}, paquetes que arreglarían lo que falta)."""
        s = SES.Sesion()
        return s.nombre(), s.capacidades(), s.paquetes_que_faltan()

    def microfonos(self):
        import sounddevice as sd
        return [d["name"] for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]

    def modelos(self):
        return MOD.estado()

    def tarjeta(self):
        """(¿hay NVIDIA?, ¿puede Whisper transcribir en ella?): el driver ve la tarjeta aunque falten cuBLAS y cuDNN, y entonces solo falla al transcribir."""
        from lina.nucleo import cuda as CUDA
        return (True, CUDA.disponibles()) if CUDA.hay_nvidia() else (False, False)

    def ia(self):
        from lina.nucleo import ia_activa
        return ia_activa.actual()

    def clave(self):
        return CL.donde_esta(self.ia().nombre)

    def llavero(self):
        return CL.llavero_disponible()

    def busqueda(self):
        """(ia.busqueda, dónde está la clave de Tavily, dónde está la clave de pago de Gemini). Solo mira: no gasta consultas."""
        return AJ.actuales(log=lambda m: None).get("ia", "busqueda"), CL.donde_esta("tavily"), CL.donde_esta("gemini_pago")

    def aislamiento(self):
        """(ia.aislar, ¿se puede aislar?, por qué no). S9: prueba bwrap con una orden vacía de solo lectura."""
        from lina.nucleo import aislamiento as AIS
        return (AJ.actuales(log=lambda m: None).get("ia", "aislar"),) + tuple(AIS.disponible())

    def detector_voz(self):
        """V6: (detector pedido en activacion.detector_voz, ¿se puede cargar Silero?, por qué no). Carga el modelo, no abre el micrófono."""
        from lina.voz import manos_libres as ML
        pedido = AJ.actuales(log=lambda m: None).get("activacion", "detector_voz")
        return (pedido,) + (ML.silero_disponible() if pedido == "silero" else (True, ""))

    def boton(self):
        """A17: (motivo, ajuste leído) del botón que activa a Lina. Solo lee /sys y el ajuste: no abre ningún dispositivo."""
        from lina.nucleo import boton as BOT
        return BOT.estado(AJ.actuales(log=lambda m: None).get("activacion", "boton"))

    def tavily(self):
        """E2: el cupo de Tavily de este mes (búsquedas de uso real y de medidas, topes, agotado hasta). Solo lee su archivo: no llama a Tavily."""
        from lina.nucleo import cupo_tavily as CUP
        return CUP.resumen()

    def busqueda_detalle(self):
        """(¿DuckDuckGo encendido?, cuándo nos tomó por un robot la última vez o None, [(«pago»|«gratis», desde, hasta)] de las claves de Gemini que no se
        prueban con la búsqueda de Google). Solo lee archivos de estado: no busca nada."""
        from lina.nucleo import busqueda as BUS
        from lina.nucleo import ia as IA
        return IA.hay_reserva(), IA.ultimo_robot(), BUS.estado_google()

    def servicio(self):
        """'activo' | 'inactivo' | 'sin_systemd'."""
        if PL.detectar_init() != "systemd":
            return "sin_systemd"
        r = subprocess.run(["systemctl", "--user", "is-active", "lina.service"], capture_output=True, text=True, timeout=10)
        return estado_servicio(r.stdout)

    def proceso(self):
        try:
            os.kill(int(RUT.PID.read_text().strip()), 0)
            return True
        except (OSError, ValueError):
            return False

    def atajo(self):
        return ATAJO.ya_hay_atajo(ATAJO.escritorio(), Path.home())

    def ajustes(self):
        return AJ.solo_lectura()

    def enlace(self):
        return (Path.home() / ".local" / "bin" / "lina").exists()

    def red(self):
        socket.create_connection(self.ia().servidor(), timeout=6).close()
        return True

    def modelos_fijados(self):
        """A3: (los modelos fijados en uso, los que ya no están en la lista de la API) con Gemini y sus modelos de fábrica; None si no aplica.
        Mirar la lista no gasta cupo."""
        from lina.nucleo import claves
        from lina.nucleo import proveedor_gemini as PG
        ia = self.ia()
        fijados = sorted({m for m in ia.rapido + ia.profundo + ia.mini if m in PG.ALIAS_DE})
        if ia.nombre != "gemini" or not fijados:
            return None
        lista, error = ia.proveedor.modelos(claves.obtener("gemini"))
        if lista is None:
            raise RuntimeError(error)
        return fijados, [m for m in fijados if m not in lista]

    def probar_clave(self):
        from lina.nucleo import claves
        ia = self.ia()
        if ia.nombre == "gemini":
            return BIEN.validar_clave(claves.obtener("gemini"))
        from lina.nucleo import proveedores as P
        r = ia.proveedor.turno(ia.clave(), (ia.rapido or [""])[0], "Responde solo: ok", [{"rol": "user", "texto": "ok"}], max_salida=8, timeout=20)
        if not isinstance(r, P.ErrorIA):
            return True, "funciona"
        if r.tipo == "auth":
            return False, T("el servicio dice que esa clave no es válida")
        if r.tipo == "cuota":
            return True, T("es válida (ahora mismo has llegado al límite)")
        return None, r.resumen or T("no he podido probarla")


def _seguro(f, defecto=None):
    try:
        return f()
    except Exception as e:
        return defecto if defecto is not None else e


def comprobar(s=None, red=False):
    """[(estado, tema, detalle, cómo se arregla)]. Nunca lanza: lo que no se puede mirar sale como aviso."""
    s = s or Sondas()
    r = []

    def a(estado, tema, detalle, arreglo=""):
        r.append((estado, tema, detalle, arreglo))

    sis = _seguro(s.sistema)
    if isinstance(sis, Exception):
        a(AVISO, T("Sistema"), T("no he podido detectarlo ({sis})", sis=sis))
        sis = {}
    else:
        a(OK if sis.get("familia") else AVISO, T("Sistema"), T("{v1} · gestor {v2} · escritorio {v3} ({v4})", v1=sis.get('distro'), v2=sis.get('gestor') or 'desconocido', v3=sis.get('escritorio') or '?', v4=sis.get('sesion') or '?'),
          "" if sis.get("familia") else T("Distribución no reconocida: Lina funciona, pero no instalará paquetes sola. Mira  lina sistema"))
    py = _seguro(s.python, (0, 0, 0))
    origen, hay_uv = _seguro(s.python_origen, ("sistema", False))
    en_rango = (3, 11) <= tuple(py[:2]) <= (3, 14)
    detalle = ".".join(map(str, py)) + " " + (T("de uv") if origen == "uv" else T("del sistema")) + T(" · Lina {__version__}", __version__=__version__)
    if not en_rango:
        a(MAL, "Python", detalle, T("Lina está comprobada con Python 3.11 a 3.14: repite el instalador, que elige uno de esos"))
    elif origen == "sistema" and hay_uv:
        a(AVISO, "Python", detalle, T("Si tu distribución sube Python de versión, Lina dejará de arrancar. Repite el instalador y usará el Python de uv"))
    else:
        a(OK, "Python", detalle)
    falta = _seguro(s.base_que_falta)
    if isinstance(falta, Exception):
        a(AVISO, T("Paquetes del sistema"), T("no he podido comprobarlos ({falta})", falta=falta))
    elif falta:
        a(MAL, T("Paquetes del sistema"), T("faltan: ") + ", ".join(falta), _seguro(lambda: PL.orden_canonica_instalar(falta), "") or "")
    else:
        a(OK, T("Paquetes del sistema"), T("los necesarios están instalados"))
    esc = _seguro(s.escritorio)
    if isinstance(esc, Exception):
        a(AVISO, T("Escritorio"), T("no he podido mirarlo ({esc})", esc=esc))
    else:
        nombre, caps, paquetes = esc
        a(OK, T("Escritorio"), nombre)
        etiqueta = {"ventana": T("Ventana activa"), "captura": T("Captura de pantalla"), "portapapeles": T("Portapapeles"), "indicador": T("Resplandor de escucha")}
        arreglo = _seguro(lambda: PL.orden_canonica_instalar(paquetes), "") if paquetes else ""
        for clave, (metodo, nota) in caps.items():
            if metodo:
                a(AVISO if nota else OK, etiqueta[clave], T("con {metodo}", metodo=metodo) + (f" ({nota})" if nota else ""))
            else:
                a(AVISO if clave != "captura" else MAL, etiqueta[clave], nota, arreglo if isinstance(arreglo, str) else "")
    audio = _seguro(s.audio)
    a(OK if audio and not isinstance(audio, Exception) else AVISO, T("Sonido"), audio if audio and not isinstance(audio, Exception) else T("no detecto PipeWire ni PulseAudio"),
      "" if audio and not isinstance(audio, Exception) else T("Sin servidor de sonido Lina no oye ni habla: instala pipewire (o pulseaudio) y arráncalo"))
    mics = _seguro(s.microfonos)
    if isinstance(mics, Exception):
        a(MAL, T("Micrófono"), T("no puedo consultar los dispositivos ({v1}: {v2})", v1=type(mics).__name__, v2=str(mics)[:90]), T("Instala PortAudio (lina preparar o install.sh lo hace) y revisa el sonido"))
    elif not mics:
        a(MAL, T("Micrófono"), T("no hay ninguno de entrada"), T("Enchufa un micrófono o actívalo en los ajustes de sonido"))
    else:
        a(OK, T("Micrófono"), T("{v1} dispositivo(s): {v2}", v1=len(mics), v2=mics[0]) + (" …" if len(mics) > 1 else ""))
    m = _seguro(s.modelos)
    if isinstance(m, Exception):
        a(AVISO, T("Modelos"), T("no he podido mirarlos ({m})", m=m))
    else:
        a(OK if m["whisper"] else MAL, T("Whisper (voz a texto)"), "listo" if m["whisper"] else T("sin descargar"), "" if m["whisper"] else "lina modelos")
        if not m["voz"]:
            a(MAL, T("Voz de Lina"), T("la voz elegida no está instalada"), "lina modelos")
        elif m["voz_integra"] is False:
            a(MAL, T("Voz de Lina"), T("{v1}: los archivos no son los que se descargaron", v1=m['voz']), T("Bórrala y vuelve a bajarla:  lina voz  y elige otra vez"))
        else:
            a(OK, T("Voz de Lina"), m["voz"] + ("" if m["voz_integra"] else T(" (sin huella para verificar)")))
    nvidia, librerias = _seguro(getattr(s, "tarjeta", lambda: (False, False)), (False, False))
    procesador = _seguro(lambda: s.ajustes().get("voz", "reconocimiento_procesador"), "auto")
    if nvidia and procesador != "cpu":
        if librerias:
            a(OK, T("Tarjeta NVIDIA para la voz"), T("librerías CUDA listas"))
        else:
            a(AVISO, T("Tarjeta NVIDIA para la voz"), T("faltan sus librerías CUDA (cuBLAS y cuDNN): Whisper va en la CPU, más lento"), "lina modelos gpu")
    ia = _seguro(getattr(s, "ia", lambda: None))
    ia = None if isinstance(ia, Exception) else ia
    nombre = "Gemini" if ia is None or ia.nombre == "gemini" else ia.nombre
    proveedor = "gemini" if ia is None else ia.nombre
    if ia is not None and nombre != "Gemini":
        listo, falta = ia.listo()
        a(OK if listo else MAL, T("IA activa"), T("{v1} con {v2}", v1=ia.nombre, v2=', '.join(ia.rapido) or T('ningún modelo')) + ("" if listo else f": {falta}"),
          "" if listo else T("lina ia   (o vuelve a Gemini, que es gratis:  lina ia volver)"))
    cl = _seguro(s.clave)
    if isinstance(cl, Exception):
        a(AVISO, T("Clave de {nombre}", nombre=nombre), T("no he podido mirarla ({cl})", cl=cl))
    elif cl:
        a(OK, T("Clave de {nombre}", nombre=nombre), T("guardada en {cl}", cl=cl))
    elif ia is not None and ia.local:
        a(OK, T("Clave de {nombre}", nombre=nombre), T("no hace falta con un servidor propio"))
        cl = "sin clave"
    else:
        a(MAL, T("Clave de {nombre}", nombre=nombre), T("no hay ninguna: Lina no puede responder"), T("lina bienvenida   (la clave es gratuita)") if nombre == "Gemini" else f"lina clave {proveedor}")
    bus = _seguro(getattr(s, "busqueda", lambda: None))
    if isinstance(bus, Exception):
        a(AVISO, T("Búsqueda en internet"), T("no he podido mirarla ({bus})", bus=bus))
    elif bus:
        modo, tavily, pago = bus
        if modo == "auto":
            if pago or tavily:
                que = " + ".join(([T("Gemini con tu clave de pago")] if pago else []) + ([T("Tavily (clave en {cl})", cl=tavily)] if tavily else []))
                a(OK, T("Búsqueda en internet"), T("auto: {que}, y si no dan nada, Wikipedia y wikis de juegos", que=que))
            else:
                a(AVISO, T("Búsqueda en internet"), T("auto, sin Tavily ni clave de pago: solo Wikipedia y wikis de juegos (nada de noticias, precios, horarios ni resultados)"),
                  T("lina bienvenida   (una clave gratuita de Tavily)"))
        elif modo == "tavily":
            a(OK, T("Búsqueda en internet"), T("tavily (lo elegiste tú): solo Tavily, clave guardada en {cl}", cl=tavily) if tavily
              else T("tavily (lo elegiste tú), pero sin clave: sin datos de hoy (resultados, horarios, noticias)"),
              T("Con «auto» también buscaría con tu clave de pago de Gemini y en Wikipedia:  lina config poner ia.busqueda auto") if tavily
              else T("lina clave tavily   (gratis en tavily.com), o «auto» para buscar al menos en Wikipedia:  lina config poner ia.busqueda auto"))
        elif modo == "google" and nombre != "Gemini":
            a(AVISO, T("Búsqueda en internet"), T("google solo existe con Gemini: ahora no hay búsqueda"), T("lina config poner ia.busqueda auto"))
        elif modo == "google":
            a(OK if pago else AVISO, T("Búsqueda en internet"), T("google (lo elegiste tú): solo la de Gemini, con tu clave de pago") if pago
              else T("google (lo elegiste tú), pero no hay clave de pago: no funcionará"),
              "" if pago else T("lina clave gemini_pago   (o «auto»:  lina config poner ia.busqueda auto)"))
        else:
            a(OK, T("Búsqueda en internet"), T("desactivada en ia.busqueda (ni Wikipedia); «búscalo igualmente» busca en esa petición"))
        cupo = _seguro(getattr(s, "tavily", lambda: None), None) if tavily and modo in ("auto", "tavily") else None
        if isinstance(cupo, dict):
            tope = T("de {t}", t=cupo["tope_real"]) if cupo["tope_real"] else T("sin tope")
            if cupo["agotado_hasta"]:
                a(AVISO, T("Tavily"), T("agotado hasta el día {dia} ({fecha}): hasta entonces no lo llamo{resto}", dia=cupo["agotado_hasta"].day,
                                        fecha=cupo["agotado_hasta"].strftime("%d/%m"), resto=T(" y busco en Wikipedia y en las wikis") if modo == "auto" else ""),
                  T("Si has ampliado el plan, vuelve a guardar la clave:  lina clave tavily"))
            else:
                a(OK, T("Tavily"), T("este mes, {n} búsquedas {tope} (ia.tavily_mes) y {m} de medidas, de {tm}", n=cupo["real"], tope=tope, m=cupo["medida"],
                                     tm=cupo["tope_medidas"]))
        reserva, robot, bloqueos = _seguro(getattr(s, "busqueda_detalle", lambda: (False, None, [])), (False, None, []))
        if modo in ("auto", "google"):
            for tipo, desde, _hasta in bloqueos:
                cuando = time.strftime("%d/%m %H:%M", time.localtime(desde))
                a(AVISO, T("Búsqueda de Google"), T("tu clave de pago dio un 429 sin detalle el {cuando} (puede ser el tope de gasto de tu cuenta de Google); se vuelve a probar "
                                                    "mañana o al cambiar la clave", cuando=cuando) if tipo == "pago"
                  else T("en las pruebas tu clave de Gemini no ha podido usarla (429 sin detalle, {cuando}); se vuelve a probar al cambiar la clave de Gemini", cuando=cuando))
        if reserva and modo != "ninguna":
            detalle = T("encendido (ia.busqueda_reserva): poco fiable, suele tomar a los programas por robots; ve tu consulta y tu dirección IP")
            if robot and time.time() - robot < 86400:
                detalle += T(" · te bloqueó el {cuando}: suele ser por tu dirección IP y Lina no lo esquiva; vuelve a probar a los 30 min",
                             cuando=time.strftime("%d/%m %H:%M", time.localtime(robot)))
            a(AVISO, "DuckDuckGo", detalle, "lina config poner ia.busqueda_reserva false")
    ais = _seguro(getattr(s, "aislamiento", lambda: None))
    if isinstance(ais, tuple):
        modo, puede, motivo = ais
        titulo = T("Aislar las órdenes de la IA")
        if modo == "no":
            a(OK, titulo, T("apagado (ia.aislar = no, de fábrica)") + ("" if puede else T("; este sistema tampoco podría: {motivo}", motivo=motivo)),
              T("Para probarlo:  lina config poner ia.aislar auto") if puede else "")
        elif puede:
            a(OK, titulo, T("{modo}: las órdenes de la IA se ejecutan aisladas con bwrap", modo=modo))
        elif modo == "auto":
            a(AVISO, titulo, T("auto, pero no se puede: {motivo}. Las órdenes se ejecutan sin aislar, como siempre", motivo=motivo))
        else:
            a(MAL, titulo, T("si, pero no se puede: {motivo}. Solo se ejecuta lo que solo lee y lo inocuo", motivo=motivo),
              T("lina config poner ia.aislar auto   (o instala bubblewrap)"))
    det = _seguro(getattr(s, "detector_voz", lambda: None))
    if isinstance(det, tuple):
        pedido, puede, motivo = det
        if pedido != "silero":
            a(OK, T("Manos libres: cómo corta tus frases"), T("por volumen (el de siempre)"))
        elif puede:
            a(OK, T("Manos libres: cómo corta tus frases"), T("silero (detector de voz humana)"))
        else:
            a(AVISO, T("Manos libres: cómo corta tus frases"), T("pides silero, pero no se puede cargar ({motivo}): corta por volumen", motivo=motivo),
              T("lina config poner activacion.detector_voz volumen"))
    bot = _seguro(getattr(s, "boton", lambda: None))
    if isinstance(bot, tuple) and bot[0] != "apagado":
        from lina.nucleo import boton as BOT
        a(OK if bot[0] in ("listo", "no_conectado") else AVISO, T("Botón para activar a Lina"), BOT.texto_estado(*bot),
          "" if bot[0] in ("listo", "no_conectado", "sin_permiso") else "lina boton aprender")
    if not _seguro(s.llavero, False):
        a(AVISO, T("Llavero del sistema"), T("no disponible: las claves van a un archivo solo tuyo (600)"), T("Opcional: instala libsecret (secret-tool) y un llavero (GNOME Keyring o KWallet)"))
    serv = _seguro(s.servicio)
    if serv == "activo":
        a(OK, T("Servicio"), T("lina.service activo"))
    elif serv == "sin_systemd":
        a(OK if _seguro(s.proceso, False) else AVISO, T("Servicio"), T("sin systemd: ") + (T("Lina está en marcha") if _seguro(s.proceso, False) else T("Lina no está en marcha")),
          "" if _seguro(s.proceso, False) else T("Arráncala con:  lina  (o cierra y abre sesión si el arranque automático está puesto)"))
    elif isinstance(serv, Exception):
        a(AVISO, T("Servicio"), T("no he podido consultarlo ({serv})", serv=serv))
    else:
        a(MAL, T("Servicio"), T("lina.service está {serv}", serv=serv), T("systemctl --user enable --now lina.service   (o  lina preparar)"))
    if serv != "sin_systemd":
        a(OK if _seguro(s.proceso, False) else AVISO, T("Proceso"), T("en marcha") if _seguro(s.proceso, False) else T("no veo el proceso de Lina"), "" if _seguro(s.proceso, False) else "systemctl --user restart lina")
    a(OK if _seguro(s.atajo, False) else AVISO, T("Atajo de teclado"), T("hay un atajo para Lina") if _seguro(s.atajo, False) else T("no encuentro ningún atajo"), "" if _seguro(s.atajo, False) else "lina atajo")
    a(OK if _seguro(s.enlace, False) else AVISO, T("Comando «lina»"), T("en ~/.local/bin") if _seguro(s.enlace, False) else T("no está en ~/.local/bin"), "" if _seguro(s.enlace, False) else "lina preparar")
    aj = _seguro(s.ajustes)
    if isinstance(aj, Exception):
        a(MAL, T("Ajustes"), T("no se pueden leer ({aj})", aj=aj), "lina config")
    else:
        cap = aj.get("privacidad", "capturas")
        a(OK, T("Ajustes"), T("perfil {v1} · capturas de pantalla: {cap}", v1=aj.get('autonomia', 'perfil'), cap=cap), "" if cap != "preguntar" else T("Aún no has decidido lo de las capturas:  lina privacidad"))
    if red:
        try:
            s.red()
        except Exception as e:
            a(MAL, "Red", T("no llego a {v1} ({v2})", v1='Google' if nombre == 'Gemini' else ia.servidor()[0], v2=type(e).__name__), T("Comprueba tu conexión, el cortafuegos o el proxy"))
        else:
            a(OK, T("Red"), T("llego a Google") if nombre == "Gemini" else T("llego a {servidor}", servidor=ia.servidor()[0]))
            if cl and not isinstance(cl, Exception):
                ok, det = _seguro(s.probar_clave, (None, T("no he podido probarla")))
                a(OK if ok else AVISO if ok is None else MAL, T("Clave en uso"), det, "" if ok is not False else f"lina clave {proveedor}")
                mf = _seguro(s.modelos_fijados)
                if isinstance(mf, Exception):
                    a(AVISO, T("Modelos de la IA"), T("no he podido mirar la lista de Google ({e})", e=mf))
                elif mf:
                    fijados, retirados = mf
                    if retirados:
                        a(AVISO, T("Modelos de la IA"), T("Google ya no ofrece {m}: Lina usa su alias «-latest» mientras tanto", m=", ".join(retirados)),
                          T("Actualiza Lina (lina update) o fija otro modelo en config.toml (lina ia modelos)"))
                    else:
                        a(OK, T("Modelos de la IA"), T("fijados y disponibles: {m}", m=", ".join(fijados)))
    return r


def formatear(resultados, color=False):
    lineas = []
    for estado, tema, detalle, arreglo in resultados:
        lineas.append(f" {SIMBOLO[estado]} {tema}: {detalle}")
        if arreglo:
            lineas.append(f"     → {arreglo}")
    mal = sum(e == MAL for e, *_ in resultados)
    av = sum(e == AVISO for e, *_ in resultados)
    lineas.append("")
    lineas.append(T("Todo en orden.") if not mal and not av else T("{mal} problema(s) y {av} aviso(s).", mal=mal, av=av) + (T(" Empieza por los marcados con ✘.") if mal else ""))
    return "\n".join(lineas)


_IP4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CLAVE = re.compile(r"\b(?:AIza[\w-]{20,}|AQ\.[\w-]{20,}|sk-[\w-]{20,}|gh[pousr]_\w{20,}|[A-Za-z0-9_-]{32,})\b")
_MAC = re.compile(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b")


def anonimizar(texto, home=None, usuario=None, equipo=None):
    """Quita del texto lo que identifica a la persona o al equipo."""
    home = str(home if home is not None else Path.home())
    usuario = usuario if usuario is not None else (os.environ.get("USER") or "")
    equipo = equipo if equipo is not None else socket.gethostname()
    if home and home != "/":
        texto = texto.replace(home, "~")
    texto = _CORREO.sub("<correo>", texto)
    texto = _MAC.sub("<mac>", texto)
    texto = _IP4.sub("<ip>", texto)
    texto = _CLAVE.sub("<clave>", texto)
    for dato, marca in sorted(((usuario, "<usuario>"), (equipo, "<equipo>")), key=lambda p: -len(p[0] or "")):    # el más largo primero
        if dato and len(dato) > 2:
            texto = re.sub(rf"(?<![\w]){re.escape(dato)}(?![\w])", marca, texto)
    return texto


def principal(argv, sondas=None, salida=print, **anon):
    if "-h" in argv or "--help" in argv:
        salida(T("lina doctor [--red] [--informe]\n  Comprueba la instalación y dice cómo arreglar lo que falle. No cambia nada.\n"
                 "  --red       prueba también la conexión y la clave de Gemini\n  --informe   lo mismo sin datos personales, para pegar en una incidencia"))
        return 0
    res = comprobar(sondas, red="--red" in argv)
    texto = formatear(res)
    if "--informe" in argv:
        texto = anonimizar(f"Lina {__version__} · Python {sys.version.split()[0]}\n" + texto, **anon)
    salida(texto)
    return 1 if any(e == MAL for e, *_ in res) else 0
