# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6: la columna «la entendería Lina» del banco `lina probar-voz oye`. La «orden entendida» del banco exige que lo transcrito lleve las palabras de la
orden esperada; en el uso real, ese texto va a las órdenes directas y, si no encaja, a la IA, que puede entenderlo aunque venga torcido («Chube un poco
el volumen»). Aquí cada orden transcrita pasa por Lina como pasaría de verdad, pero sin ejecutar nada (lo mismo que `lina probar-ia`: las herramientas
se apuntan y la IA recibe respuestas enlatadas), y se compara lo que haría con lo que haría con la orden esperada bien escrita.

Solo con la clave gratuita (la de pago no existe dentro) y sin Tavily ni búsquedas reales; una pausa entre órdenes por el límite por minuto, un tope de
llamadas por pasada, y si la clave gratuita da un 429, se para y se dice. Las acciones de las órdenes esperadas se guardan para no repetirlas.
"""
import json
import time
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from lina.nucleo import directas as DIR
from lina.nucleo.idioma import T
from lina.voz import manos_libres as ML

TOPE_LLAMADAS = 60                 # por pasada (y por informe)
PAUSA_S = 4.0                      # entre una orden y la siguiente
POR_MINUTO = 15                    # la gratuita admite 15 llamadas por minuto en Flash-Lite
MARGEN = 8                         # lo que puede gastar una orden (hasta 7 en las pasadas medidas): se espera a tener ese hueco en el minuto
ATAJOS = ("_intentar_directa", "_intentar_contenido", "_intentar_receta_pasos")     # lo que el asistente haría por código, de verdad, sin la IA
META = {"mas_herramientas", "pensar_a_fondo"}
CORTOS = 3                         # un valor de hasta tantas palabras es una «acción» (subir, bajar, navegador…): tiene que coincidir tal cual


class Tope(Exception):
    """Se ha llegado al tope de llamadas de la pasada."""


class Cupo(Exception):
    """La clave gratuita ha dado un 429: se para."""


def _n(x):
    return " ".join(ML.normalizar(str(x)).replace("¿", "").replace("?", "").split()).strip(" .,;:!¡")


def _plano(valor):
    if isinstance(valor, dict):
        return {k: _plano(v) for k, v in sorted(valor.items())}
    if isinstance(valor, (list, tuple)):
        return [_plano(v) for v in valor]
    return _n(valor) if isinstance(valor, str) else valor


def mismos_argumentos(a, b):
    """¿Dos argumentos de herramienta piden lo mismo? Los valores cortos (acciones, nombres) tienen que coincidir tal cual; el texto libre (una orden de
    la terminal, una consulta), parecerse mucho."""
    a, b = _plano(a or {}), _plano(b or {})
    if set(a) != set(b):
        return False
    for k in a:
        x, y = a[k], b[k]
        if isinstance(x, str) and isinstance(y, str) and (len(x.split()) > CORTOS or len(y.split()) > CORTOS):
            if SequenceMatcher(None, x, y).ratio() < 0.75:
                return False
        elif x != y:
            return False
    return True


def comparar(ref, oida):
    """«sí» (Lina haría lo mismo), «no» (otra cosa, o nada) o «revisar» (por caminos distintos: una orden directa y la IA, o sin herramientas)."""
    if not ref or not oida:
        return "no"
    if ref["via"] != oida["via"]:
        return "revisar"
    if ref["via"] == "directa":
        return "sí" if ref["id"] == oida["id"] and _plano(ref["datos"]) == _plano(oida["datos"]) else "no"
    if ref["via"] == "codigo":
        return "sí" if ref["id"] == oida["id"] else "no"
    hr, ho = ref["herramientas"], oida["herramientas"]
    if not hr or not ho:
        return "revisar" if not hr and not ho else "no"
    if sorted(n for n, _ in hr) != sorted(n for n, _ in ho):
        return "no"
    usadas = list(ho)
    for nombre, args in hr:
        igual = next((i for i, (n, a) in enumerate(usadas) if n == nombre and mismos_argumentos(args, a)), None)
        if igual is None:
            return "no"
        usadas.pop(igual)
    return "sí"


def describir(accion):
    if not accion:
        return "—"
    if accion["via"] == "directa":
        return f"{T('orden directa')} {accion['id']} {json.dumps(accion['datos'], ensure_ascii=False)}"
    if accion["via"] == "codigo":
        return T("lo haría el código, sin la IA: {que}", que=accion["id"])
    return ", ".join(f"{n} {json.dumps(a, ensure_ascii=False)[:80]}" for n, a in accion["herramientas"]) or T("sin herramientas: «{d}»", d=accion["dice"][:80])


class Juez:
    """Lo que haría Lina con un texto, sin ejecutar nada: la orden directa si la hay; si no, las herramientas que elige la IA (con respuestas enlatadas)."""

    def __init__(self, tope=TOPE_LLAMADAS, pausa=PAUSA_S, preparar=None, pasar=None, dormir=time.sleep, llamadas_de=None, fallos_de=None, reiniciar=None,
                 reloj=time.monotonic, por_minuto=POR_MINUTO):
        self.tope, self.pausa, self.dormir, self.reloj, self.por_minuto = tope, pausa, dormir, reloj, por_minuto
        self._marcas = []                                    # (cuándo, llamadas) del último minuto
        self.llamadas, self.consultas = 0, 0
        self._preparar, self._pasar = preparar, pasar
        self._llamadas_de, self._fallos_de, self._reiniciar = llamadas_de, fallos_de, reiniciar
        self._lina = None

    def _cargar(self):
        if self._lina is None:
            if self._preparar is None:
                from lina.nucleo import banco_ia as BIA
                from lina.nucleo import ia as IA
                from lina.nucleo import probar_busqueda as PB
                from lina.nucleo import probar_ponme as PON
                self._preparar = PON._asistente
                self._pasar = lambda texto, A, a, ab: BIA.pasar(SimpleNamespace(frase=texto, antes=()), A, a, ab, PON.pasar)
                self._llamadas_de, self._fallos_de, self._reiniciar = IA.llamadas_de_la_peticion, IA.fallos_de_la_peticion, PB.reiniciar_pausas
            self._lina = self._preparar()
            sin_atajos(self._lina[1])
        return self._lina

    def _esperar_hueco(self):
        """Que esta orden quepa en el límite por minuto de la gratuita: si no, espera a que salgan las llamadas más viejas."""
        while True:
            ahora = self.reloj()
            self._marcas = [(t, n) for t, n in self._marcas if ahora - t < 60]
            if not self._marcas or sum(n for _, n in self._marcas) + MARGEN <= self.por_minuto:
                return
            self.dormir(self._marcas[0][0] + 60.5 - ahora)

    def accion(self, texto, sin_directa=False):
        d = None if sin_directa else DIR.entender(texto)
        if d:
            return {"via": "directa", "id": d[0], "datos": d[1]}
        if self.llamadas >= self.tope:
            raise Tope()
        A, a, abiertas = self._cargar()
        cual = por_codigo(A, a, texto)
        if cual:                                             # el asistente lo haría por código antes de la IA (y de verdad): no se le pasa
            return {"via": "codigo", "id": cual}
        if self.consultas and self.pausa:
            self.dormir(self.pausa)
        self._esperar_hueco()
        if self._reiniciar:
            self._reiniciar()
        llamadas, dicho = self._pasar(texto, A, a, abiertas)
        self.consultas += 1
        hechas = int(self._llamadas_de() if self._llamadas_de else 0)
        self.llamadas += hechas
        self._marcas.append((self.reloj(), hechas))
        if any(clase in ("cuota", "diario") for clase, _ in (self._fallos_de() if self._fallos_de else [])):
            raise Cupo()
        return {"via": "ia", "herramientas": [(n, dict(x or {})) for n, x in llamadas if n not in META], "dice": str(dicho)[:300]}


def por_codigo(A, a, texto):
    """¿Lo cogería el asistente por código antes de llegar a la IA (el tope de gasto, el manos libres, el modo privado, las fuentes, la memoria, los
    alias, reiniciar o cancelar)? Esos caminos actúan de verdad, así que el juez no le pasa ese texto: solo dice cuál sería. Son los mismos que mira
    `Asistente._atender`, y solo se les pregunta (entienden, no hacen)."""
    if A is None:
        return ""
    def mod(nombre) -> Any:
        return getattr(A, nombre, None)
    for cual, mirar in (("tope de gasto", lambda: mod("PRES").entender_tope(texto) is not None),
                        ("bloqueo", lambda: mod("H").destruccion_total(texto)),
                        ("manos libres", lambda: mod("ML") and mod("ML").entender_orden(texto)),
                        ("modo privado", lambda: mod("C").entender_modo_privado(texto)),
                        ("fuentes", lambda: mod("FUE").entender(texto)),
                        ("memoria", lambda: mod("MEM").entender(texto)),
                        ("alias", lambda: mod("C").entender_alias(texto)),
                        ("reiniciar", lambda: a.quiere_reiniciar(texto)),
                        ("cancelar", lambda: mod("C").quiere_cancelar(texto))):
        if mirar():
            return cual
    return ""


def sin_atajos(a):
    """El juez nunca deja que el asistente haga algo por código, de verdad: ni la orden directa («baja el volumen» bajaba el volumen de verdad, porque
    solo se apuntaban las herramientas de la IA), ni abrir una página por su cuenta, ni repetir una receta. Las directas las mira el juez sin ejecutarlas;
    lo demás lo decide la IA, con sus herramientas apuntadas."""
    for nombre in ATAJOS:
        if a is not None and hasattr(a, nombre):
            setattr(a, nombre, lambda *x, **k: None)


def cargar_referencias(ruta):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar_referencias(ruta, refs):
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    Path(ruta).write_text(json.dumps(refs, ensure_ascii=False, indent=1), encoding="utf-8")


def aplicar(datos, juez, referencias, salida=print):
    """Pone en cada frase del informe «ia» (sí, no, revisar o sin medir) y «ia_accion». → (frases miradas, motivo de parada o "")."""
    filas = [f for f in datos.get("frases") or [] if f.get("detectado")]
    miradas, parada = 0, ""
    for f in datos.get("frases") or []:
        if not f.get("detectado"):
            f["ia"] = T("no")                                  # no oyó el nombre: no hubo orden
    for f in filas:
        oidas = [o for o in f.get("oidas") or [] if str(o).strip()]
        if not oidas:
            f["ia"] = T("no")
            continue
        oida, esperada = oidas[-1], f["orden"]
        if _n(oida) == _n(esperada):
            f["ia"] = T("sí")                                  # bien escrita: lo mismo, sin preguntar
            continue
        try:
            if esperada not in referencias:
                referencias[esperada] = juez.accion(esperada)
            accion = juez.accion(oida)
            ref = referencias[esperada]
            if ref["via"] == "directa" and accion["via"] == "ia":
                clave = "ia: " + esperada                      # la bien escrita va por una directa: ¿qué haría la IA con ella?
                if clave not in referencias:
                    referencias[clave] = juez.accion(esperada, sin_directa=True)
                ref = referencias[clave]
        except Tope:
            parada = T("se ha llegado al tope de {n} llamadas de esta pasada", n=juez.tope)
            break
        except Cupo:
            parada = T("la clave gratuita ha dado un 429 (sin cupo por ahora): me paro")
            break
        f["ia"] = {"sí": T("sí"), "no": T("no"), "revisar": T("revisar")}[comparar(ref, accion)]
        f["ia_accion"] = describir(accion)
        f["ia_referencia"] = describir(ref)
        miradas += 1
        salida(T("  «{o}» (era «{e}»): {r}", o=oida, e=esperada, r=f["ia"]))
    for f in filas:
        f.setdefault("ia", T("sin medir"))
    return miradas, parada


def resumen(filas):
    """{forma: (sí, revisar, n)}."""
    salida: dict = {}
    for f in filas:
        s, r, n = salida.get(f["forma"], (0, 0, 0))
        salida[f["forma"]] = (s + (f.get("ia") == T("sí")), r + (f.get("ia") == T("revisar")), n + 1)
    return salida


def principal_ia(ruta, salida=print, juez=None, referencias=None, informe=None):
    """`lina probar-voz oye ia INFORME.json`: la columna «la entendería Lina» sobre un informe en vivo ya guardado (con --guardar-transcripcion). Deja al
    lado el informe con la columna (mismo nombre, terminado en -ia)."""
    from lina.nucleo import ia as IA
    from lina.nucleo import medida_gasto as MG
    from lina.nucleo import probar_oye as PO
    ruta = Path(ruta)
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        salida(T("No puedo leer {ruta}: {e}", ruta=ruta, e=e))
        return 2
    if not any("oidas" in f for f in datos.get("frases") or []):
        salida(T("Ese informe no guarda las órdenes transcritas: hace falta uno hecho con --guardar-transcripcion."))
        return 2
    pendientes = sum(1 for f in datos["frases"] if f.get("detectado") and [o for o in f.get("oidas") or [] if o]
                     and _n(f["oidas"][-1]) != _n(f["orden"]))
    salida(T("«La entendería Lina», solo con la clave gratuita: {n} órdenes que mirar con la IA, unas {m} llamadas (tope {t}).", n=pendientes,
             m=pendientes * 4, t=TOPE_LLAMADAS))
    ruta_refs = PO.CARPETA / "ia_referencias.json"
    referencias = cargar_referencias(ruta_refs) if referencias is None else referencias
    juez = juez or Juez()
    with MG.solo_gratis(), IA.solo_medida():
        miradas, parada = aplicar(datos, juez, referencias, salida)
    guardar_referencias(ruta_refs, referencias)
    datos["ia"] = {"miradas": miradas, "llamadas": juez.llamadas, "parada": parada}
    texto = (informe or PO.informe_en_vivo)(datos, datos.get("etiqueta", ""), datos.get("ajustes") or {}, datos.get("condicion", ""))
    destino = ruta.with_name(ruta.stem + "-ia")
    destino.with_suffix(".json").write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    destino.with_suffix(".txt").write_text(texto + "\n", encoding="utf-8")
    salida("\n" + texto)
    salida(T("\nGuardado en {ruta}", ruta=destino.with_suffix(".txt")))
    if parada:
        salida(T("Parado: {motivo}.", motivo=parada))
    return 0 if not parada else 3
