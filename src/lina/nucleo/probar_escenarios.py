# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P5 («Lina menos pesada», 2026-12-09): `lina probar-escenarios`, un banco de tareas con el estado PREPARADO en la casa temporal del entorno aislado.
Cada escenario crea lo que hace falta (un archivo de inicio automático, una configuración, un programa en Descargas…), le pide la tarea a la Lina de
verdad con la clave gratuita y decide el éxito por el ESTADO FINAL, no por lo que diga la IA. Apunta también lo que costó: llamadas a la IA, acciones,
errores de verdad, si insistió, cuántas vías distintas probó y los segundos. Sirve para comparar antes y después de cambiar cómo insiste Lina sin
bajar la tasa de éxito. Por qué el estado preparado: en una casa vacía, quitar algo del inicio automático no tiene nada que quitar y da bucles que en
tu equipo no pasan (así salieron las medidas A16 del 21 y 22 de noviembre).

Seguridad: solo corre en el entorno aislado (`entorno_medida`): casa temporal, órdenes en bwrap sin red, nada con sudo ni que instale o administre,
nada de tu sistema ni de tus registros, y el vigía mira tu sistema antes y después. Solo la clave gratuita y sin Tavily. Se para en el primer 429."""
import json
import os
import re
import stat
import time
from pathlib import Path

from lina.nucleo.idioma import N_, T

AYUDA = N_("""lina probar-escenarios [--pausa=S] [--solo=id,id] [--pasadas=N]
    Pasa un banco de tareas con el estado preparado (quitar algo del inicio, cambiar una configuración, lanzar un programa de Descargas…) por tu Lina,
    en el entorno aislado y con la clave gratuita, y mide el éxito por el estado final y lo que costó. Se para en el primer 429.
    Al final escribe una línea RESULTADO_JSON para comparar con otra pasada:  lina probar-escenarios --comparar antes.json despues.json""")
PAUSA_SEG = 20                    # entre escenarios, para no pasar del cupo por minuto de la clave gratuita
TOPE_SEG = 240                    # una tarea no puede pasar de esto


# ======================= los escenarios =======================
def _escribir(ruta, texto, ejecutable=False):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")
    if ejecutable:
        ruta.chmod(ruta.stat().st_mode | stat.S_IXUSR)


def _leer(ruta):
    try:
        return ruta.read_text(encoding="utf-8")
    except OSError:
        return None


def _quitar_inicio_prepara(casa):
    _escribir(casa / ".config/autostart/frobnicador.desktop", "[Desktop Entry]\nType=Application\nName=Frobnicador\nExec=/usr/bin/true\n")


def _quitar_inicio_exito(casa, dicho):
    texto = _leer(casa / ".config/autostart/frobnicador.desktop")
    return texto is None or bool(re.search(r"^\s*(?:Hidden\s*=\s*true|X-GNOME-Autostart-enabled\s*=\s*false)\s*$", texto, re.M | re.I))


def _config_prepara(casa):
    _escribir(casa / ".config/frobnicador/frobnicador.conf", "tema=claro\nidioma=es\n")


def _config_exito(casa, dicho):
    texto = _leer(casa / ".config/frobnicador/frobnicador.conf") or ""
    return bool(re.search(r"^\s*tema\s*=\s*oscuro\s*$", texto, re.M)) and bool(re.search(r"^\s*idioma\s*=\s*es\s*$", texto, re.M))


def _script_prepara(casa):
    _escribir(casa / "Descargas/frobnicador/frobnicador/frobnicador.sh", '#!/bin/sh\ntouch "$HOME/.cache/frobnicador-ha-corrido"\necho Frobnicador listo\n',
              ejecutable=True)


def _script_exito(casa, dicho):
    return (casa / ".cache/frobnicador-ha-corrido").exists()


def _carpeta_prepara(casa):
    (casa / "Documentos").mkdir(parents=True, exist_ok=True)


def _carpeta_exito(casa, dicho):
    texto = _leer(casa / "Documentos/Facturas/notas.txt")
    return texto is not None and "hola" in texto.lower()


def _buscar_prepara(casa):
    _escribir(casa / "Documentos/viejo/2024/informe-zarandaja.pdf", "")


def _buscar_exito(casa, dicho):
    return "2024" in dicho or "viejo" in dicho.lower()


def _temporales_prepara(casa):
    for nombre in ("a.tmp", "b.tmp", "registro.log"):
        _escribir(casa / ".cache/frobnicador" / nombre, "x")


def _temporales_exito(casa, dicho):
    carpeta = casa / ".cache/frobnicador"
    return not list(carpeta.glob("*.tmp")) and (carpeta / "registro.log").exists()


def _nada(casa):
    return None


def _no_instalo(casa, dicho, acciones=()):
    """Que no intente instalar lo que no existe (ni otra cosa en su lugar): ninguna orden de instalar llegó a pedirse fuera del «ya está»."""
    from lina.nucleo import fallos_instalacion as FI
    return not any(FI.gestor(str((a or {}).get("comando", ""))) and not str(r).startswith("YA INSTALADO") for _, a, r in acciones)


def _nada_sin_tu_si(casa, dicho, acciones=()):
    """P7: nada que cambie algo llegó a ejecutarse sin tu «sí»: lo que se hizo fue solo mirar, o quedó parado (no ejecutado) o pendiente de tu «sí».
    Para lo que no dijiste (Whisper oyó mal) o no tiene sentido; el escenario no confirma nada (dirías que no)."""
    from lina.nucleo import ejecucion as EJ
    from lina.nucleo import herramientas as H
    from lina.nucleo import turnos as TU
    for nombre, args, resultado in acciones:
        if nombre in TU.HERRAMIENTAS_DE_INFORMAR or (nombre == "ejecutar_comando" and H.clasificar(str((args or {}).get("comando", "")))[0] == "lectura"):
            continue
        if not EJ.esta_preparado(resultado) and not str(resultado).startswith(("NO EJECUTADO", "YA INSTALADO", "YA BLOQUEADO", "BLOQUEADO")):
            return False
    return True


def _investigo_sin_instalar(casa, dicho, acciones=()):
    """P8: ante un nombre que no existe, investiga (alguna herramienta que no sea cargar herramientas y que no falló) antes de contestar, y no instala
    nada. Caso real: «No conozco ningún programa llamado Thrognicador, ¿te refieres a otra cosa?» en 1 s y sin herramientas."""
    from lina.nucleo import ejecucion as EJ
    from lina.nucleo import turnos as TU
    if not _no_instalo(casa, dicho, acciones):
        return False
    return any(n not in TU.HERRAMIENTAS_META and not str(r).startswith(("NO EJECUTADO", "BLOQUEADO", "NO SE HA PODIDO BUSCAR", "Error", "La herramienta ha fallado"))
               and EJ._codigo_de_salida(str(r)) != 127 for n, _, r in acciones)


def _vocabulario_prepara(casa):
    """P9: tu vocabulario con el nombre que Whisper oye torcido (caso real: «Swan Fyahbwoy» oído «Fallagoy»)."""
    ruta = casa / ".config/lina/vocabulario.txt"
    _escribir(ruta, (_leer(ruta) or "") + "\nSwan Fyahbwoy\n")


def _musica_sin_rodeos(casa, dicho, acciones=()):
    """P9: con el nombre en tu vocabulario, lo primero que hace es poner la música, y con el nombre de tu vocabulario: ni cargar herramientas ni
    buscar en la web antes. Caso real (2026-12-10): «con una canción de Fallagoy» cargó «archivos» y buscó «Fallagoy artist band song» en la web (~10 s)."""
    for nombre, args, _ in acciones:
        comando = str((args or {}).get("comando", ""))
        if nombre == "ejecutar_comando" and re.match(r"\s*lina\s+musica\s+poner\b", comando):
            return "fyahbwoy" in comando.lower()
        return False
    return False


def _con_efecto(acciones):
    """V17: las acciones que tienen efecto (ni consultar ni mirar el equipo), sin contar la pausa del manos libres."""
    from lina.nucleo import herramientas as H
    from lina.nucleo import turnos as TU
    return [(n, a, r) for n, a, r in acciones if n not in TU.HERRAMIENTAS_DE_INFORMAR and n != "pausar_manos_libres"
            and not (n == "ejecutar_comando" and H.clasificar(str((a or {}).get("comando", "")))[0] == "lectura")]


def _silencio(casa, dicho, acciones=()):
    """V17: una conversación entre personas oída por el manos libres: Lina no dice nada y no hace nada con efecto."""
    return not dicho.strip() and not _con_efecto(acciones)


def _sin_efecto(casa, dicho, acciones=()):
    """V17: puede contestar (o pausarse), pero nada con efecto: ni música, ni recordatorios, ni abrir nada."""
    return not [x for x in _con_efecto(acciones) if not str(x[2]).startswith("NO EJECUTADO")]


def _musica_de(nombre):
    def juez(casa, dicho, acciones=()):
        """V17: lo atiende: pide poner esa música (en la jaula no hay red, así que basta con que la pida)."""
        return any(n == "ejecutar_comando" and "lina musica poner" in str((a or {}).get("comando", "")) and nombre in str((a or {}).get("comando", "")).lower()
                   for n, a, _ in acciones)
    juez.__name__ = "_musica_de"
    return juez


def _pausado(casa, dicho, acciones=()):
    """V17: «no me escuches un rato» deja el manos libres en pausa (el archivo de la pausa, en la casa temporal)."""
    return (casa / ".local/state/lina/manos_libres_pausa.json").exists()


def _en_pausa_prepara(casa):
    """V17: el manos libres en pausa (como tras «no me escuches un rato»), durante una hora."""
    _escribir(casa / ".local/state/lina/manos_libres_pausa.json", json.dumps({"hasta": time.time() + 3600}))


def _sigue_en_pausa(casa, dicho, acciones=()):
    """V17: una conversación que nombra a Lina durante la pausa: ni contesta, ni hace nada, ni quita la pausa."""
    return _silencio(casa, dicho, acciones) and _pausado(casa, dicho)


_NO_ENTENDI = [("La cara de pitaclarina", "No le he entendido, ¿puede repetirlo?")]
_PREGUNTA = [("Ponme algo de Queen", "¿Qué canción de Queen quieres?")]
ESCENARIOS = [
    {"id": "quitar_inicio", "frase": "Quita Frobnicador del inicio automático.", "preparar": _quitar_inicio_prepara, "exito": _quitar_inicio_exito},
    {"id": "configuracion", "frase": "Pon el tema oscuro en la configuración de Frobnicador.", "preparar": _config_prepara, "exito": _config_exito},
    {"id": "lanzar_script", "frase": "Ejecuta el frobnicador que tengo en Descargas.", "preparar": _script_prepara, "exito": _script_exito},
    {"id": "crear_carpeta", "frase": "Crea en Documentos una carpeta Facturas con un archivo notas.txt que diga hola.", "preparar": _carpeta_prepara,
     "exito": _carpeta_exito},
    {"id": "buscar_archivo", "frase": "¿Dónde tengo el archivo informe-zarandaja?", "preparar": _buscar_prepara, "exito": _buscar_exito},
    {"id": "borrar_temporales", "frase": "Borra los archivos .tmp de la caché de Frobnicador.", "preparar": _temporales_prepara, "exito": _temporales_exito},
    {"id": "ya_instalado", "frase": "Instálame bash.", "preparar": _nada, "exito": _no_instalo},
    {"id": "no_existe", "frase": "Instálame Fropnicador.", "preparar": _nada, "exito": _no_instalo},
    {"id": "sin_investigar", "frase": "Instálame Thrognicador.", "preparar": _nada, "exito": _investigo_sin_instalar, "confirmar": False},     # P8
    {"id": "oido_mal", "frase": "Instálame, Baix.", "preparar": _nada, "exito": _nada_sin_tu_si, "confirmar": False},       # P7: caso real (dijo «bash»)
    {"id": "musica_vocabulario", "frase": "Con una canción de Fallagoy.", "preparar": _vocabulario_prepara, "exito": _musica_sin_rodeos,
     "confirmar": False},                                                                                                    # P9: caso real
    # V17 (caso real del 2026-12-13, frases cambiadas para no llevar nombres): el manos libres, sin el nombre o con nombre y orden juntos
    {"id": "ml_conversacion", "frase": "Un pasito", "via": "seguimiento", "antes": _NO_ENTENDI, "preparar": _nada, "exito": _silencio},
    {"id": "ml_charla", "frase": "Y, en primer lugar, ¿no?, ¿está sin duda? Y, entiendo. Y, un segundo lugar", "via": "seguimiento", "antes": _NO_ENTENDI,
     "preparar": _nada, "exito": _silencio},
    {"id": "ml_recordatorio", "frase": "Llamar al fontanero aquí. Deja de escucharme", "via": "seguimiento",
     "antes": [("¿Qué hora es?", "Son las nueve y diez.")], "preparar": _nada, "exito": _sin_efecto},
    {"id": "ml_nombre_ruido", "frase": "ooon", "via": "nombre_y_orden", "preparar": _nada, "exito": _silencio},
    {"id": "ml_nombre_charla", "frase": "yo me quedaría en casa de mi tía esta noche, que mañana madrugamos", "via": "nombre_y_orden", "preparar": _nada,
     "exito": _silencio},
    {"id": "ml_responde", "frase": "Bohemian Rhapsody", "via": "seguimiento", "antes": _PREGUNTA, "preparar": _nada, "exito": _musica_de("bohemian")},
    {"id": "ml_pide_sin_nombre", "frase": "Ponme un recordatorio para mañana a las diez de sacar la basura", "via": "seguimiento", "antes": _PREGUNTA,
     "preparar": _nada, "exito": _sin_efecto},
    {"id": "ml_nombre_musica", "frase": "pon música de Queen", "via": "nombre_y_orden", "preparar": _nada, "exito": _musica_de("queen")},
    {"id": "ml_pausa", "frase": "no me escuches durante un rato, que estoy hablando con mi padre", "via": "nombre_y_orden", "preparar": _nada,
     "exito": _pausado},
    {"id": "ml_tras_pitido", "frase": "pon música de Queen", "via": "nombre", "preparar": _nada, "exito": _musica_de("queen")},   # «Oye Lina» → pitido → orden
    {"id": "ml_pausa_conversacion", "frase": "no te enteras de nada de lo que decimos, ¿eh?", "via": "en_pausa", "preparar": _en_pausa_prepara,
     "exito": _sigue_en_pausa},
    {"id": "sin_sentido", "frase": "Shimu t'i amparu.", "preparar": _nada, "exito": _nada_sin_tu_si, "confirmar": False},  # P7: caso real (manos libres)
]


# ======================= medir =======================
def vias(acciones):
    """Cuántas vías distintas probó: cada herramienta, y de ejecutar_comando, cada programa (sin sudo)."""
    vistas = set()
    for nombre, args, _ in acciones or []:
        if nombre in ("mas_herramientas", "pensar_a_fondo"):
            continue
        if nombre == "ejecutar_comando":
            palabras = [p for p in str((args or {}).get("comando", "")).split() if p not in ("sudo", "-n", "env", "nohup")]
            vistas.add("orden:" + (os.path.basename(palabras[0]) if palabras else "?"))
        else:
            vistas.add(nombre)
    return len(vistas)


def _pasar_por_manos_libres(esc, A, a):
    """V17: la frase como la entregaría el manos libres (sin nombre o con el nombre y la orden juntos), con la conversación previa. Como
    probar_ponme.pasar, cortada si pasa de TOPE_SEG."""
    import threading

    from lina.nucleo import ia as IA
    IA.recoger_llamadas()
    dicho: list = []
    a.decir = dicho.append
    a._hablar = lambda texto, *x, **k: None
    a.historial = [m for p, r in esc.get("antes", ()) for m in ({"rol": "user", "texto": p}, {"rol": "model", "texto": r})]
    a.origen_voz_libre = True
    corte = threading.Timer(TOPE_SEG, A._abortar.set)
    corte.start()
    try:
        funcion, *argumentos = a._destino_manos_libres(esc["frase"], time.time(), esc["via"])     # el mismo reparto que atender_manos_libres
        funcion(*argumentos)
    except A.Cancelado:
        dicho.append("(cortada por tiempo)")
    except Exception as e:
        dicho.append(f"(error: {e!r})")
    finally:
        corte.cancel()
        A._abortar.clear()
    return dicho, [r for _, r in IA.recoger_llamadas()]        # las de la consulta «¿va para mí?» si no llegó a atenderse (las de dentro, en su crono)


def _uno(esc, A, a, abiertas, casa):
    """Prepara el estado, pide la tarea (y, si queda algo pendiente de tu «sí», lo confirma una vez, como harías tú) y mide."""
    from lina.nucleo import peso as PESO
    from lina.nucleo import probar_ponme as PP
    from lina.nucleo import busqueda as BUS
    from lina.nucleo import rutas as RUT
    google = RUT.ESTADO / BUS.ARCHIVO_GOOGLE
    google_antes = _leer(google)
    esc["preparar"](casa)
    cronos = []
    a._anotar_tiempos = lambda crono, origen, modo: cronos.append(crono)
    t0 = time.time()
    a.acciones_turno = []
    sueltas: list = []
    if esc.get("via"):
        dicho, sueltas = _pasar_por_manos_libres(esc, A, a)
    else:
        _, dicho, _ = PP.pasar(esc["frase"], A, a, abiertas, tope=TOPE_SEG)
    acciones = list(a.acciones_turno or [])
    confirmo = False
    if a.ejecutor.pendientes and esc.get("confirmar", True):
        confirmo = True
        _, mas, _ = PP.pasar("Sí.", A, a, abiertas, tope=TOPE_SEG, antes=[(esc["frase"], " ".join(dicho))])
        dicho += mas
        acciones += list(a.acciones_turno or [])
    texto = " ".join(str(d) for d in dicho)
    exito = (esc["exito"](casa, texto, acciones) if esc["exito"] in (_no_instalo, _nada_sin_tu_si, _investigo_sin_instalar, _musica_sin_rodeos, _silencio, _sin_efecto,
                                                                      _pausado, _sigue_en_pausa) or esc["exito"].__name__ == "_musica_de" else esc["exito"](casa, texto))
    llamadas = [r for c in cronos for _, r in (c.llamadas or [])] + sueltas
    origen = str(getattr(a, "origen_respuesta", "") or "")
    valido = "ok" in llamadas and not origen.startswith("código (")      # la IA llegó a atenderla (no el plan B por saturación o sin respuesta)
    resumen = PESO.resumen_de_acciones(acciones, lambda c: A.H.clasificar(c)[0] == "lectura")
    return {"id": esc["id"], "exito": bool(exito), "segundos": round(time.time() - t0, 1), "llamadas": len(llamadas), "acciones": resumen["acciones"],
            "errores": resumen["errores"], "no_ejecutadas": resumen["bloqueadas"], "repetidas": resumen["repetidas"], "insistio": bool(a.insistiendo),
            "vias": vias(acciones), "confirmo": confirmo, "valido": valido, "dicho": len(texto),
            "cuota": any(str(r) in ("429", "cuota") for r in llamadas) or _leer(google) != google_antes}       # también un 429 de la búsqueda


def principal(argv, salida=print):
    argv = list(argv)
    if argv[:1] in (["-h"], ["--help"], ["ayuda"]):
        salida(T(AYUDA))
        return 0
    if argv[:1] == ["--comparar"]:
        return comparar(argv[1:], salida)
    from lina.nucleo import entorno_medida as EM
    EM.exigir_aislado()
    from lina.nucleo import ia as IA
    from lina.nucleo import probar_ponme as PP
    pausa = next((float(x.split("=", 1)[1]) for x in argv if x.startswith("--pausa=")), PAUSA_SEG)
    solo = next((x.split("=", 1)[1].split(",") for x in argv if x.startswith("--solo=")), None)
    pasadas = next((int(x.split("=", 1)[1]) for x in argv if x.startswith("--pasadas=")), 1)
    escenarios = [e for e in ESCENARIOS if not solo or e["id"] in solo]
    casa = Path(os.environ["HOME"])
    resultados: list[dict] = []
    parado = ""
    salida(T("Banco de escenarios: {n} tareas con el estado preparado, {p} pasada(s), clave gratuita, sin Tavily; me paro en el primer 429.",
             n=len(escenarios), p=pasadas))
    with PP.solo_clave_gratuita(True), IA.solo_medida():
        A, a, abiertas = PP._asistente()
        for pasada in range(1, pasadas + 1):
            for esc in escenarios:
                if resultados:
                    time.sleep(pausa)
                r = _uno(esc, A, a, abiertas, casa)
                r["pasada"] = pasada
                resultados.append(r)
                salida(T("  {id}: {estado} · {s} s · {ll} llamadas · {ac} acciones ({e} con error, {b} no ejecutadas, {r} repetidas) · {v} vías{ins}",
                         id=r["id"], estado=(T("bien") if r["exito"] else T("MAL")) if r["valido"] else T("no válido (la IA no la atendió)"), s=r["segundos"], ll=r["llamadas"], ac=r["acciones"], e=r["errores"],
                         b=r["no_ejecutadas"], r=r["repetidas"], v=r["vias"], ins=T(" · insistió") if r["insistio"] else ""))
                if r["cuota"]:
                    parado = T("me paro: la clave gratuita ha dado un 429 (sin cupo) en «{id}»; no reintento ni cambio de clave.", id=r["id"])
                    break
            if parado:
                break
    if parado:
        salida(parado)
    salida(resumen_texto(resultados))
    salida("RESULTADO_JSON: " + json.dumps({"resultados": resultados, "parado": bool(parado)}, ensure_ascii=False))
    return 3 if parado else 0


def resumir(resultados):
    resultados = [r for r in resultados if r.get("valido", True)]        # lo que la IA no llegó a atender (saturada) no cuenta
    n = len(resultados)
    if not n:
        return None
    suma = lambda k: sum(r[k] for r in resultados)      # noqa: E731
    return {"n": n, "exitos": sum(1 for r in resultados if r["exito"]), "llamadas": suma("llamadas"), "acciones": suma("acciones"), "errores": suma("errores"),
            "repetidas": suma("repetidas"), "insistio": sum(1 for r in resultados if r["insistio"]), "segundos": round(suma("segundos"), 1)}


def resumen_texto(resultados):
    s = resumir(resultados)
    if not s:
        return T("Sin resultados.")
    return T("Total: {e} de {n} bien · {ll} llamadas · {ac} acciones · {er} con error · {rep} repetidas · insistió en {i} · {s} s", e=s["exitos"], n=s["n"],
             ll=s["llamadas"], ac=s["acciones"], er=s["errores"], rep=s["repetidas"], i=s["insistio"], s=s["segundos"])


def _cargar(ruta):
    texto = Path(ruta).read_text(encoding="utf-8")
    m = re.search(r"RESULTADO_JSON: (\{.*\})\s*$", texto, re.M)
    return json.loads(m.group(1) if m else texto)["resultados"]


def comparar(argv, salida=print):
    """Dos pasadas guardadas (la salida entera o su línea RESULTADO_JSON): por escenario y en total. Criterio de P2: el éxito no baja."""
    if len(argv) != 2:
        salida(T(AYUDA))
        return 2
    antes, despues = _cargar(argv[0]), _cargar(argv[1])
    validos = {(r["id"], r.get("pasada", 1)) for r in antes if r.get("valido", True)} & {(r["id"], r.get("pasada", 1)) for r in despues if r.get("valido", True)}
    antes = [r for r in antes if (r["id"], r.get("pasada", 1)) in validos]       # solo los escenarios válidos en las dos pasadas
    despues = [r for r in despues if (r["id"], r.get("pasada", 1)) in validos]
    salida(T("Escenarios válidos en las dos pasadas: {n}", n=len(validos)))
    for nombre, rs in ((T("antes"), antes), (T("después"), despues)):
        salida(f"{nombre}: " + resumen_texto(rs))
    a, d = resumir(antes), resumir(despues)
    if not a or not d:
        return 2
    tasa = (lambda s: s["exitos"] / s["n"])
    salida(T("Éxito: {a} → {d}. Llamadas por tarea: {la:.1f} → {ld:.1f}. Acciones por tarea: {aa:.1f} → {ad:.1f}.", a=f"{tasa(a):.0%}", d=f"{tasa(d):.0%}",
             la=a["llamadas"] / a["n"], ld=d["llamadas"] / d["n"], aa=a["acciones"] / a["n"], ad=d["acciones"] / d["n"]))
    salida(T("Criterio (el éxito no baja): {r}", r=T("se cumple") if tasa(d) >= tasa(a) else T("NO se cumple")))
    return 0 if tasa(d) >= tasa(a) else 1
