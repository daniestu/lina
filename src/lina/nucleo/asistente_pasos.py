# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Recetas de pasos (fase 12b): aprender de cualquier petición cumplida la secuencia que funcionó, y repetirla sin IA cuando la misma petición vuelve.

Aprender: al terminar una petición que se dio por cumplida, se guardan SOLO los pasos que cambiaron algo y funcionaron (no las exploraciones ni los intentos
fallidos), más la lectura que lo comprobó. Repetir: si lo que pides es, palabra por palabra, algo que ya se cumplió así, el código repite esos pasos con las
mismas herramientas y las mismas reglas de seguridad (un paso crítico sigue pidiendo tu atajo; una receta no da permisos nuevos), repite la comprobación y
lo dice. Si algo no sale como la vez anterior, la IA toma el relevo contándole lo que pasó."""
import json
import os
import re
import shlex
import threading

from lina.nucleo import comandos as C
from lina.nucleo import herramientas as H
from lina.nucleo.idioma import T
from lina.nucleo import ejecucion as EJ
from lina.nucleo.registro import log
from typing import TYPE_CHECKING

# Herramientas que solo miran o ayudan a encontrar el camino: no forman parte de la receta
EXPLORACION = {"buscar_ajuste_kde", "mirar_pantalla", "ver_pantalla", "observar_config", "buscar_clave_en_binarios", "ver_recetas", "ver_juegos", "ver_gasto",
               "ver_papelera", "mas_herramientas", "pensar_a_fondo", "usar_receta"}
# Lo que nunca se aprende como receta aunque haya funcionado: borrar, apagar, matar procesos, instalar…
_NO_REPETIR = re.compile(r"\b(?:rm|rmdir|shred|unlink|dd|mkfs\S*|wipefs|fdisk|parted|shutdown|reboot|poweroff|halt|pkill|killall|kill|trash\S*|gio\s+trash)\b"
                         r"|--delete|--purge|\b(?:purge|remove|uninstall|erase)\b|systemctl\s+(?:suspend|hibernate|poweroff|reboot|halt)|loginctl\s+(?:terminate|kill)")
# Frases que dependen del momento o de lo que hay en pantalla: «ciérralo», «abre el último»…
_DEPENDE_DEL_CONTEXTO = set("esto eso esta este esa ese estos esos aqui ahi alli actual activa ultimo ultima anterior siguiente proximo proxima mismo misma".split())
_FECHAS = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}\b")
_ABIERTO = re.compile(r"(?:Abierto|Abriendo) «")


def _ok(herr, resultado):
    r = str(resultado)
    if EJ.esta_preparado(resultado) or r.startswith(("BLOQUEADO", "TOPE ALCANZADO")):
        return False
    if herr == "abrir_app":
        return bool(_ABIERTO.match(r))
    return EJ.salio_bien(r)


def _mira_lo_mismo(cambio, lectura):
    """¿Ese comando de lectura mira justo lo que cambió el otro? Comparten alguna palabra concreta (un módulo, un dispositivo, una clave…)."""
    vacias = {"sudo", "true", "false", "enable", "disable", "status", "list", "show", "set", "get", "state", "info", "grep", "echo", "tee", "service",
              "systemctl", "user", "now", "yes", "off", "default", "device", "devices"}

    def palabras(c):
        return {p for p in re.findall(r"[a-z0-9_]{4,}", c.lower()) if p not in vacias}
    return bool(palabras(cambio) & palabras(lectura))


_VERBOS_DE_LEER = {"get", "list", "show", "status", "info", "print", "read", "query", "devices", "paired-devices", "is-active", "is-enabled", "get-volume",
                   "get-mute", "list-sinks", "list-sources", "kreadconfig5", "kreadconfig6"}
_VERBOS_DE_CAMBIAR = {"set", "write", "enable", "disable", "start", "stop", "restart", "block", "unblock", "on", "off", "reset", "add", "remove", "mask", "unmask",
                      "trust", "connect", "disconnect", "pair", "toggle", "load", "unload", "kwriteconfig5", "kwriteconfig6", "set-volume", "set-mute"}


def _parece_lectura(cmd):
    """Un comando que solo mira (gsettings get, rfkill list…), aunque el clasificador lo trate como cambio por prudencia."""
    try:
        palabras = {os.path.basename(t) for t in shlex.split(cmd)}
    except ValueError:
        return False
    return bool(palabras & _VERBOS_DE_LEER) and not (palabras & _VERBOS_DE_CAMBIAR) and not re.search(r"[;&|<>`]|\$\(", cmd.replace("| grep", "").replace("| head", ""))


if TYPE_CHECKING:                                    # M5: lo que esta parte usa del Asistente completo, para mypy (al ejecutarse, nada)
    from lina.nucleo.asistente_base import BaseAsistente as _Base
else:
    _Base = object


class MixinPasos(_Base):
    def _recetas_de_pasos_activas(self):
        from lina.nucleo import ajustes as AJ
        try:
            return bool(AJ.actuales(log=lambda m: None).get("directas", "recetas"))
        except Exception:
            return False

    # ======================= repetir =======================
    def _intentar_receta_pasos(self, pregunta, crono):
        """Si lo pedido ya se cumplió antes con una receta de pasos fiable, la repite aquí sin llamar a la IA. Devuelve (frase, id) o None (y todo sigue como
        siempre; si la receta empezó y falló, la IA recibe una nota con lo ocurrido)."""
        self._nota_pasos = ""
        REC = self._REC()
        try:
            if REC is None or not self._recetas_de_pasos_activas() or self.ejecutor.pendientes:
                return None
            hallada = REC.para_frase(pregunta)
            if not hallada:
                return None
            receta, valor = hallada
            self.nueva_tarea()                                   # (una receta no usa la captura: no se espera)
            self.pregunta_pura = self.ejecutor.pregunta_pura = pregunta
            self.ejecutor.borrado_definitivo = False
            self.ejecutor.continuar = None                       # una receta no espera tareas en segundo plano: si algo tarda, se lo dejo a la IA
            try:
                with crono.medir("herramientas"):
                    frase, nota = self._repetir_pasos(receta, valor)
            finally:
                self.ejecutor.continuar = self._continuar_peticion
            self.ejecutor.recetas_diferidas = []
            if frase is None:
                self.ejecutor.cancelar()
                REC.resultado_pasos(receta["id"], False)
                self._nota_pasos = nota
                log(f"Receta {receta['id']} («{receta['ajuste']}»): {nota or 'no ha salido como la vez anterior'}; se lo dejo a la IA")
                return None
            if receta.get("por_nombrar"):                         # S9l: la receta que se acaba de usar pide su nombre general, sin retrasar la respuesta
                threading.Thread(target=self._nombrar_pendiente, kwargs={"receta": receta}, daemon=True).start()
            return frase, "receta"
        except Exception as e:
            if type(e).__name__ == "Cancelado":
                raise
            self.ejecutor.continuar = self._continuar_peticion
            log(f"Receta de pasos: fallo {e!r}; se lo dejo a la IA")
            return None

    @staticmethod
    def _REC():
        from lina.nucleo import asistente as _A
        return _A.REC

    def _repetir_pasos(self, receta, valor):
        """Hace los pasos con las herramientas de siempre. Devuelve (frase, "") si salió bien, o (None, nota para la IA) si no."""
        REC, ej = self._REC(), self.ejecutor
        if valor is not None and not re.fullmatch(r"\d{1,4}", str(valor)):
            return None, ""
        pasos, hechos = receta["pasos"], []
        pendiente = ""
        for i, p in enumerate(pasos, 1):
            args = REC.con_valor(p["args"], valor)
            herr = p["herr"]
            if herr == "ejecutar_comando":
                comando = " ".join(str(args.get("comando", "")).split())
                if H.clasificar(comando)[0] in {"bloqueado", "instalar", "lanzar"} or _NO_REPETIR.search(comando):
                    return None, f"la receta ya no es válida: el paso {i} ahora no se puede repetir tal cual"
                r = ej.herramienta(args)
            elif herr == "abrir_app":
                r = ej.abrir_app(args.get("nombre", ""))
            else:
                r = ej.sistema(herr, dict(args))
            if EJ.esta_preparado(r):                         # paso crítico: lo manda al «sí» del usuario como siempre; es el último o la receta ya no vale
                if i != len(pasos):
                    return None, f"el paso {i} ahora pide confirmación y no es el último"
                pendiente = _limpio_corto(args.get("motivo") or receta["ajuste"])
                hechos.append(f"{i} (pendiente de confirmación)")
                break
            if not _ok(herr, r) or (p.get("comprobado") and not EJ.esta_comprobado(r)) or ej.duda:
                return None, (f"se repitió la receta «{receta['ajuste']}» (r. {receta['id']}) y falló en el paso {i} ({herr}); pasos ya hechos: "
                              f"{', '.join(hechos) or 'ninguno'}. Comprueba el estado actual antes de seguir y descubre el camino desde cero")
            hechos.append(str(i))
        if pendiente:
            return T("Esto necesita tu confirmación: {motivo}. ¿Lo hago?", motivo=pendiente), ""
        if receta.get("comprobar"):
            r = str(ej.herramienta({"comando": receta["comprobar"], "motivo": "comprobar el resultado"}))
            esperado = receta.get("esperado", "")
            if receta.get("valor_usado") and valor:
                esperado = esperado.replace(receta["valor_usado"], str(valor))
            if not EJ.salio_bien(r) or not REC.coincide_salida(esperado, " ".join(r.splitlines()[1:])):
                return None, (f"se repitió la receta «{receta['ajuste']}» (r. {receta['id']}) pero la comprobación no dio lo de la vez anterior "
                              f"(esperaba «{esperado[:80]}», dio «{' '.join(r.splitlines()[1:])[:80]}»); los pasos ya están hechos. Mira el estado y arréglalo si hace falta")
        REC.resultado_pasos(receta["id"], True)
        return (self._frase_sin_comprobar() or T("Hecho.")), ""       # S9l: «hecho» solo si el efecto se ha comprobado

    # ======================= aprender =======================
    def _frase_para_receta(self):
        """La petición que se cumplió, tal como la dijiste. None si lo último que dijiste es un seguimiento («ahora desactívala») que no la describe."""
        from lina.nucleo.turnos import es_seguimiento, peticion_de_receta
        actual = str(self.pregunta_pura or "")
        if es_seguimiento(actual) and not H.es_afirmativo(actual):
            return None
        texto = peticion_de_receta(self.historial, actual)
        m = re.search(r"Pregunta:\s*(.*?)(?:\n\[SISTEMA|$)", str(texto), re.S)
        return (m.group(1) if m else str(texto)).strip()

    def _aprender_pasos(self):
        """Al terminar una petición dada por buena: si hizo algo que se puede repetir, apunta los pasos. Nunca estropea la respuesta."""
        REC, ej = self._REC(), self.ejecutor
        if REC is None or not self._recetas_de_pasos_activas() or ej.receta_turno or ej.duda or ej.contaminado:
            return
        por_hechos = self._cumplida_por_hechos()                 # S9g: dada por cumplida por los hechos del cambio, no por si Gemini contestó
        insistio_mal = self.insistiendo and not getattr(self, "_insistio_bien", False)       # P4: tras insistir, si salió bien por los hechos, sí
        if not por_hechos and (not self.turno_aceptado or ej.pendientes or insistio_mal):
            return
        frase, previa = self._frase_para_receta(), False
        if not frase:                                            # S9h: parece reaccionar a lo anterior («No quiero que…», «ahora…»)
            frase = str(self.pregunta_pura or "").strip()
            previa = any(h.get("rol") == "user" for h in (self.historial or []))   # el hecho: ¿hay algo antes a lo que pueda referirse?
            if not frase:
                return
        palabras = set(C.normalizar(frase).split())
        # «ciérralo», «desactívala», o un «no…» con algo dicho antes: dependen de a qué se refiera en ese momento. No impide aprender (lo deciden los
        # hechos): impide el atajo sin IA, y la receta solo se apunta si la IA le da un nombre general a partir de lo que se hizo
        atajo = not previa and not (palabras & _DEPENDE_DEL_CONTEXTO or any(len(w) >= 6 and re.search(r"[aei](?:lo|la|los|las)$", w) for w in palabras))
        efectos, lecturas = [], []                               # (posición, herramienta, datos, resultado, comando)
        for i, (n, a, r) in enumerate(self.acciones_turno):
            a, r = a or {}, (r if isinstance(r, str) else str(r))     # M4: tal cual, con sus hechos (comprobado…)
            if n in EXPLORACION:
                continue
            if n not in REC.HERRAMIENTAS_REPETIBLES:
                return                                           # hizo algo que no se sabe repetir (notas, documentos, búsquedas…)
            if n == "ejecutar_comando":
                cmd = " ".join(str(a.get("comando", "")).split())
                clase = H.clasificar(cmd)[0]
                if clase == "lectura" or _parece_lectura(cmd):
                    if _ok(n, r):
                        lecturas.append((i, cmd, r))
                    continue
                if not _ok(n, r):
                    continue                                     # intento fallido: no forma parte de lo que funcionó
                if clase not in {"autonomo", "inocuo", "critico"} or _NO_REPETIR.search(cmd) or _FECHAS.search(cmd) or len(cmd) > 300 or H._es_lanzamiento_persistente(cmd):
                    return
                try:
                    shlex.split(cmd)
                except ValueError:
                    return
                cmd = H.sin_carpeta_personal(cmd, H._HOME)       # S9j: con ~, nunca tu usuario (como las que apunta el código)
                if H._HOME.rstrip("/") + "/" in cmd:
                    return                                       # tu carpeta dentro de comillas simples: no se puede quitar, no se apunta
                efectos.append((i, n, {"comando": cmd, "motivo": a.get("motivo", "")}, r, cmd, clase))
            else:
                if not _ok(n, r):
                    continue
                if n == "ventanas":
                    ventana = re.sub(r"\W+", " ", str(a.get("ventana", "")).lower()).strip()
                    if ventana not in ("", "activa") and ventana not in re.sub(r"\W+", " ", frase.lower()):
                        return                                   # actúa sobre una ventana que la frase no nombra: depende de lo que hubiera abierto
                efectos.append((i, n, {k: v for k, v in a.items() if isinstance(v, (str, int, float, bool))}, r, "", "sistema"))
        seguidos: list = []
        for e in efectos:
            if not seguidos or (seguidos[-1][1], seguidos[-1][2]) != (e[1], e[2]):
                seguidos.append(e)
        efectos = seguidos
        if not efectos or len(efectos) > REC.MAX_PASOS:
            return
        criticos = [e for e in efectos if e[5] == "critico"]
        if len(criticos) > 1 or (criticos and efectos[-1] is not criticos[0]):
            return                                               # un solo paso crítico y al final: lo que sigue a un «sí» no se puede encadenar solo
        ultimo = efectos[-1]
        verificada, comprobar, esperado = False, "", ""
        if ultimo[1] != "ejecutar_comando" and EJ.esta_comprobado(ultimo[3]):
            verificada = True                                    # la herramienta de sistema ya comprueba el estado real después de cambiarlo
        else:
            cambio = " ".join(e[4] for e in efectos if e[4])
            lectura = next(((cmd, r) for i, cmd, r in reversed(lecturas) if i > ultimo[0] and _mira_lo_mismo(cambio, cmd)), None)
            if lectura:
                salida = " ".join(lectura[1].splitlines()[1:])[:160]
                if salida.strip():
                    verificada, comprobar, esperado = True, lectura[0], salida
        pasos = [{"herr": e[1], "args": e[2], **({"comprobado": True} if e[1] != "ejecutar_comando" and EJ.esta_comprobado(e[3]) else {})} for e in efectos]
        sin_original = [r for e in efectos if e[4] for r in H.sombras_sin_original(e[4])]
        if sin_original:                                         # S9j: tapa en tu carpeta algo que no existe en el sistema (un nombre mal puesto)
            log(f"Receta de pasos descartada: tapa lo que no existe en el sistema ({', '.join(H.sin_carpeta_personal(r, H._HOME) for r in sin_original)})")
            return
        hecha = REC.ya_hecha(pasos)
        if not hecha and len(pasos) == 1 and pasos[0]["herr"] == "ejecutar_comando":
            comando = REC.para_comando(" ⏎ ".join(H.sin_carpeta_personal(pasos[0]["args"]["comando"], H._HOME).split("\n")))
            hecha = (comando, None) if comando else None
        if hecha:                                                # S9j: lo hecho ya era una receta guardada: se refuerza, no se apunta otra igual
            REC.reforzar(hecha[0]["id"], "la petición hizo lo mismo y salió bien")
            ej.receta_turno = True
            if hecha[0].get("por_nombrar"):                      # S9l: y si aún no tenía nombre general, lo pide ahora
                self._nombrar_pendiente(receta=hecha[0])
            return
        nombre, valor = "", ""
        try:                                                     # S9g: el nombre general de R2 (y la palabra que cambia)
            general = self._generalizar_receta(frase, "\n".join(e[4] or json.dumps(e[2], ensure_ascii=False) for e in efectos))
            if general and general[0]:
                nombre, valor = general
        except Exception as e:
            log(f"Receta de pasos: sin nombre general ({e!r})")
        # S9i: si la consulta falló, se apunta con un nombre provisional y el general se vuelve a pedir al final de otra petición
        receta = REC.aprender_pasos(frase, pasos, comprobar, esperado, verificada, nombre=nombre, valor=valor, atajo=atajo,
                                    por_nombrar=atajo and not nombre)      # lo que depende del momento, solo con nombre general (S9h)
        if receta:
            ej.receta_turno = True


    def _nombrar_pendiente(self, receta=None):
        """S9i: una receta que se apuntó sin nombre general (falló la consulta) lo vuelve a pedir: una vez por petición, nunca en la misma petición
        en que se aprendió otra, ni en modo privado, ni tras leer contenido de fuera. S9l: `receta` = la que se acaba de usar (con la IA o sin ella),
        que lo pide aunque en esta petición no se haya aprendido nada."""
        REC, ej = self._REC(), self.ejecutor
        if REC is None or getattr(ej, "contaminado", None) or getattr(self, "modo_privado", False) or REC._en_privado():
            return
        if receta is None and getattr(ej, "receta_turno", False):
            return
        r = receta if receta is not None and receta.get("por_nombrar") else (REC.por_nombrar() if receta is None else None)
        if r and receta is not None:
            r = next((x for x in REC._cargar() if x.get("id") == r["id"] and x.get("por_nombrar")
                      and int(x.get("intentos_nombre", 0)) < REC.MAX_INTENTOS_NOMBRE), None)   # puede haberlo recibido ya, o haberse rendido
        if not r:
            return
        try:
            general = self._generalizar_receta(r.get("pedido", ""), REC.ordenes_de(r))
        except Exception as e:
            log(f"Receta {r['id']}: el nombre general sigue sin llegar ({e!r})")
            general = None
        if general and general[0]:
            REC.poner_nombre(r["id"], *general)
        else:
            REC.fallo_nombre(r["id"])


def _limpio_corto(texto):
    return re.sub(r"\s+", " ", re.sub(r"[^\w .,;:/+%()'-]", " ", str(texto or ""))).strip()[:80] or "una acción"
