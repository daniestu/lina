# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Lina se conoce a sí misma: su documentación, sus comandos y sus ajustes, a mano para consultar y para cambiar sin gastar búsquedas.

La IA decide qué hacer con esto (nada de frases fijas). Este módulo solo le da:
  · ayuda(tema): sus manuales (los mismos de docs/), la lista de comandos de la terminal, todos los ajustes con su valor actual y las voces.
  · cambiar(...): cambiar un ajuste, con las mismas protecciones de siempre. Lo que da más permisos o más gasto solo se hace si el usuario
    ha pulsado el atajo (no por «Oye Lina») y no se ha leído nada de fuera en esta petición. Las claves y el tope de gasto no se tocan desde aquí.
"""

import re

from lina.nucleo import ajustes as AJ
from lina.nucleo import grupos as G
from lina.nucleo import rutas as RUT

CARPETA = RUT.PAQUETE / "datos" / "ayuda"
# Lo que la IA nunca cambia por su cuenta: dinero y claves (los cambia el usuario con su voz o en la terminal)
INTOCABLES = {("gasto", "tope_mensual_eur"), ("gasto", "eur_por_usd"), ("gasto", "avisos_porcentaje"), ("privacidad", "almacen_claves"), ("privacidad", "capturas"),
              ("ia", "aislar"),                        # S9: el aislamiento de sus propias órdenes, tampoco
              ("activacion", "boton"), ("activacion", "boton_home"), ("activacion", "boton_mantener")}   # A17: qué dispositivo lee Lina, tampoco


# Lo que NO se puede sacar de las herramientas. Una prueba comprueba que lo que se nombra aquí existe y que cada límite sigue siendo verdad en el código.
LIMITES = (
    "Solo puedes hacer lo que permiten tus herramientas y comandos: si algo no está aquí ni en mis_ajustes, no existe.",
    "Las webs por tema las elige el usuario. Si te pide quitar o añadir una, usa gestionar_fuentes: queda pendiente de su «sí» (por manos libres, no), y si no hay ninguna con ese nombre, pregúntale cuál. También las cambia con el atajo, lina di o lina fuentes; tú solo las usas para responder con usar_fuente. "
    "En una pregunta de seguimiento puede ir a la búsqueda general, porque la comprobación solo ve esa frase. "
    "Además, leer_web lee una dirección y, si tienes buscar_web, con «dominio» busca dentro de una web, en la petición en que te la den.",
    "De una conversación a otra solo recuerdas lo que el usuario apunta diciendo «recuerda que…» con el atajo; tú no escribes en esa memoria.",
    "Lo crítico solo se confirma con el atajo: ni con «Oye Lina» ni con lina di.",
    "No puedes tocar claves, el tope de gasto ni tus propios permisos, ni leer contraseñas o cookies, ni cambiar tu propio código.",
    "Si te preguntan si puedes algo que no está aquí, contesta en una frase que hoy no está entre lo que haces y que se puede ampliar con un servidor MCP "
    "(mcp_servidores) si existe uno para eso; no lo busques en internet ni lo intentes para contestar, salvo que te pidan buscarlo o añadirlo.",
)


def resumen(con_busqueda=True):
    """La ayuda reducida que se inyecta cuando preguntan por Lina: lo que puede hacer sale de las herramientas de verdad, para que no se quede obsoleta."""
    siempre = (["buscar_web"] if con_busqueda else []) + list(G.NUCLEO)
    grupos = "; ".join(f"{g} ({d})" for g, d in G.DESCRIPCION.items() if g in G.GRUPOS)
    return ("PREGUNTAN POR TI. Di SOLO lo que consta aquí o en mis_ajustes (accion=ayuda; manuales con tema: " + ", ".join(manuales()) + "). Si no consta, di que no lo sabes o que "
            "no se puede: no lo supongas, no prometas nada y no inventes dónde dejar algo. Tus herramientas de siempre: " + ", ".join(siempre) + ". Por grupos: " + grupos
            + ". Límites: " + " ".join(LIMITES))


_ESENCIAL = re.compile(r"<!--\s*esencial:\s*(.*?)\s*-->", re.S)


def secciones():
    """{«manual: título»: texto} de las secciones de primer nivel (## …) de tus manuales. A19 (2026-12-13): lo que la IA dice de cómo funciona Lina (el
    modo privado, la privacidad, cómo se usa) sale de aquí, de la documentación que va con ella, no de su memoria. Sin el bloque de lo esencial."""
    return {k: v[0] for k, v in _secciones().items()}


def esenciales():
    """A20: {sección: lo esencial} de las secciones que lo marcan en el manual con <!-- esencial: … -->: lo que no puede perderse al resumir (lo que
    una función NO garantiza, sus límites). Lo escribe quien documenta la función, no el código."""
    return {k: v[1] for k, v in _secciones().items() if v[1]}


def _secciones():
    salida = {}
    for nombre in manuales():
        actual: str | None = None
        lineas: list[str] = []
        for linea in (CARPETA / f"{nombre}.md").read_text(encoding="utf-8").splitlines() + ["## "]:
            if linea.startswith("## "):
                if actual and any(l.strip() for l in lineas):
                    titulo = re.sub(r"\s*\(.*\)$", "", actual)                     # sin el paréntesis del título
                    texto = "\n".join(lineas)
                    esencial = " ".join(" ".join(m.split()) for m in _ESENCIAL.findall(texto))
                    salida[f"{nombre}: {titulo}"] = (_ESENCIAL.sub("", texto).strip(), esencial)
                actual, lineas = linea[3:].strip(), []
            elif actual is not None:
                lineas.append(linea)
    return salida


def sobre_mi(seccion=None, con_busqueda=True):
    """A19: lo que devuelve la herramienta sobre_mi. Siempre el resumen (lo que puedes hacer, sacado de las herramientas de verdad, y los límites); con
    `seccion`, además esa sección de tus manuales. Una sección que no existe no se adivina: se dicen las que hay. A20: si la sección marca lo esencial,
    va delante, y el asistente lo añade tal cual a la respuesta (para que un resumen corto no se lo deje)."""
    texto = resumen(con_busqueda)
    if not seccion:
        return texto
    todas = _secciones()
    if seccion in todas:
        cuerpo, esencial = todas[seccion]
        delante = (f"\n\nLO ESENCIAL de «{seccion}» se añadirá tal cual al final de tu respuesta: no lo repitas, contesta solo lo concreto que pregunta "
                   f"(sin contradecirlo):\n{esencial}") if esencial else ""
        return texto + delante + f"\n\nSECCIÓN «{seccion}» DE TU MANUAL (es lo que consta; no añadas nada que no esté aquí):\n{cuerpo}"
    return texto + f"\n\nNo hay ninguna sección «{seccion}». Hay: {'; '.join(todas)}."


def manuales():
    return sorted(p.stem for p in CARPETA.glob("*.md") if "." not in p.stem) if CARPETA.is_dir() else []


def _ajustes_con_valores(aj):
    filas = []
    for seccion, claves in AJ.ESQUEMA.items():
        filas.append(f"[{seccion}] {AJ.TITULOS[seccion]}")
        for clave, (_defecto, tipo, restr, nota) in claves.items():
            limites = f" (de {restr[0]} a {restr[1]})" if tipo in ("int", "float") and restr else (f" (opciones: {', '.join(restr)})" if tipo == "opcion" else "")
            filas.append(f"  {seccion}.{clave} = {AJ.a_toml(aj.get(seccion, clave))}{limites} · {nota}")
    return "\n".join(filas)


def _voces():
    from lina.voz import voces
    actual = voces.voz_elegida()
    lineas = []
    for nombre, ficha in voces.catalogo().items():
        lineas.append(f"  {'*' if nombre == actual else ' '} {nombre}: {ficha['descripcion']} "
                      f"[{'instalada' if voces.instalada(nombre) else 'se descarga al elegirla'}]")
    return ("Voces (* = la actual). Solo consta el género de las que lo dicen (femenina/masculina); de las demás no lo sabemos: no lo inventes, "
            "haz que el usuario las oiga (accion=probar_voz) y que decida él:\n" + "\n".join(lineas))


def ayuda(tema=None, aj=None):
    """Texto de consulta. Sin tema: comandos, ajustes con su valor, voces y qué manuales hay. Con tema: ese manual entero."""
    aj = aj or AJ.actuales(log=lambda m: None)
    tema = str(tema or "").strip().lower().removesuffix(".md")
    if tema:
        ruta = CARPETA / f"{tema}.md"
        if tema in manuales():
            return ruta.read_text(encoding="utf-8")
        return f"No hay manual «{tema}». Hay: {', '.join(manuales()) or 'ninguno'}."
    from lina import __main__ as principal
    return "\n\n".join([
        "COMANDOS DE LA TERMINAL (el usuario los escribe; tú usas la herramienta mis_ajustes, que hace lo mismo):\n" + principal.AYUDA.strip()
        + "\n\n" + AJ.AYUDA,
        "AJUSTES Y SU VALOR AHORA:\n" + _ajustes_con_valores(aj),
        _voces(),
        f"Manuales completos (accion=ayuda, tema=NOMBRE): {', '.join(manuales())}.",
    ])


def cambiar(clave, valor, voz_libre=False, contaminado=False, aj=None):
    """Cambia un ajuste. Devuelve (hecho, texto para la IA)."""
    aj = aj or AJ.actuales(log=lambda m: None)
    n = AJ._nombre_completo(str(clave or ""))
    if not n:
        return False, f"No existe el ajuste «{clave}». Mira los que hay con accion=ayuda."
    if n in INTOCABLES:
        return False, ("Eso no lo cambias tú: el dinero, las claves, el consentimiento de privacidad, el aislamiento de tus órdenes y el botón que activa a Lina los cambia solo el usuario. Dile que use el atajo "
                       "(«sube el tope de gasto a N euros») o la terminal: «lina config poner», «lina clave» o «lina privacidad».")
    try:
        nuevo = AJ.validar(n[0], n[1], valor)
    except ValueError as e:
        return False, f"No vale: {n[0]}.{n[1]} {e}."
    if AJ.cambio_sensible(n[0], n[1], nuevo, aj):
        if voz_libre:
            return False, ("Eso da más permisos y por seguridad solo se cambia si el usuario pulsa el atajo y lo pide él, no con «Oye Lina» "
                           "(podría haberlo dicho otra voz). Díselo en una frase.")
        if contaminado:
            return False, "En esta petición has leído contenido de fuera, así que no cambio nada que dé más permisos. Díselo y que lo pida de nuevo."
    antes = aj.get(n[0], n[1])
    aj.establecer(n[0], n[1], nuevo)
    return True, f"Hecho: {n[0]}.{n[1]} pasa de {AJ.a_toml(antes)} a {AJ.a_toml(nuevo)}."
