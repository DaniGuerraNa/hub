"""Investigar a fondo, con el sí del dueño al gasto (C-0577, decisión 510).

Es la misma `investigar.encargar`, con `a_fondo`: más tope y más tiempo, y
una tabla de opciones cuyas cifras tienen que estar en lo que citan. Por eso
es una acción y no una lectura: gasta hasta `investigar.TOPE_A_FONDO`, y eso
lo decide él. Tiene vuelta atrás —se cancela con `cancelar_investigacion`, y
el gasto tiene tope—, así que él la puede subir a `auto` en Confianza.

Nunca compra, inicia sesión, usa el navegador del dueño (390), escribe a
vendedores, descarga programas ni manda sus datos: el investigador sólo
lleva WebSearch y WebFetch (385), y la pregunta y el contexto pasan las redes
de siempre (`investigar._contexto`).
"""

from __future__ import annotations

import os

from ... import modelos
from .. import enrutador, investigar
from ..piezas import Accion


class InvestigarAFondo(Accion):
    id = "investigar_a_fondo"
    gesto = "delegar"
    nombre = "Investigar a fondo"
    resumen = ("Compara en la web varias opciones de compra (precio, envío, importación, si le queda, si se puede "
               "arreglar) y te recomienda una, con los enlaces para comprar. Nunca compra. Gasta más que una "
               "investigación normal, con su tope.")
    descripcion = ("Encarga una investigación A FONDO en la web: para elegir qué comprar (varias tiendas, precio, "
                   "envío e importación, si le queda, si se puede reconfigurar) o algo que pide comparar muchas "
                   "fuentes. Tarda hasta 40 min y gasta más que `investigar`: úsala sólo si él pide algo así; para "
                   "una pregunta puntual, `investigar`. `pregunta`: lo que hay que encontrar, con la región para "
                   "el envío («en México»), sin datos suyos ni direcciones. `contexto`: lo que hace falta saber "
                   "para elegir —lo que viste en las fotos que te mandó (medidas, el hueco, lo que tiene ahora), "
                   "lo que te dijo—, hasta 1500 caracteres, sin datos suyos; puede llevar los enlaces que ÉL pegó "
                   "en este chat, tal cual. Las fotos no se mandan: descríbelas tú. `modelo`, sólo si él nombra "
                   "uno. El resultado llega a este chat con una tabla de opciones y sus enlaces.")
    parametros = {"type": "object", "properties": {
        "pregunta": {"type": "string"}, "contexto": {"type": "string"}, "modelo": {"type": "string"}},
        "required": ["pregunta"]}
    riesgo = "reversible"
    nivel_inicial = "ask"
    # Gasto y una pregunta que sale a buscadores: nunca con el mensaje de un
    # tercero delante (404), como la lectura `investigar`.
    solo_con_el_dueno = True
    # Con su sí, `ejecutar_aprobadas` le pasa en qué hilo se pidió: ahí vuelve el resultado.
    quiere_aprobacion = True
    quiere_hilo = True

    @staticmethod
    def _modelo(params) -> str | None:
        return str(params.get("modelo") or "").strip() or None

    def comprobar(self, params):
        """Lo que se puede ver antes de pedir su sí: que haya pregunta, que el
        contexto quepa y no lleve un dato suyo, y que el modelo exista. Lo
        demás (las direcciones, que dependen de lo que él pegó en el hilo) lo
        mira `encargar` al hacerla."""
        from .. import misdatos
        if not str(params.get("pregunta") or "").strip():
            raise ValueError("falta qué investigar (`pregunta`)")
        contexto = str(params.get("contexto") or "")
        if len(contexto) > investigar.MAX_CONTEXTO:
            raise ValueError(f"el contexto pasa de {investigar.MAX_CONTEXTO} caracteres: cuéntalo más corto")
        try:
            lleva = misdatos.aparece_en(f"{params.get('pregunta') or ''} {contexto}")
        except misdatos.FichaIlegible as exc:
            raise ValueError(f"no pude leer su ficha para comprobar que no lleva datos suyos: {exc}") from None
        if lleva:
            raise ValueError("la pregunta o el contexto llevan un dato suyo y salen a buscadores de terceros: "
                             "pídelo sin ese dato")
        try:
            enrutador.modelo(investigar.trabajo(True), self._modelo(params), a_peticion=True)
        except ValueError:
            raise ValueError(enrutador.por_que_no(self._modelo(params))) from None
        return ""

    def detalle(self, con, params):
        """Lo que se gasta y con qué, para decidir el sí (leído ahora: el tope se cambia en secretario.yml)."""
        try:
            elegido = enrutador.modelo(investigar.trabajo(True), self._modelo(params), a_peticion=True)
        except ValueError:
            return [("modelo", "no vale: " + enrutador.por_que_no(self._modelo(params)))]
        tope = investigar.tope(elegido, a_fondo=True)
        return [("con", modelos.legible(elegido)),
                ("gasta hasta", f"{tope:.2f} USD equivalentes de la API".replace(".", ",")),
                ("tarda hasta", f"{investigar.TOPE_S_A_FONDO // 60} min")]

    def ejecutar(self, con, params, aprobada: bool = False, hilo: int | None = None):
        if not aprobada:
            # En `auto` (lo subió él): el hilo es el de la conversación que la pide.
            hilo = os.environ.get("SECRETARIO_HILO") or None
        modelo = self._modelo(params)
        # Con su sí, el modelo que se ve en la solicitud es su gesto (405); en
        # `auto` nadie lo vio, y uno de `modelos.A_PETICION` no pasa.
        r = investigar.encargar(con, str(params.get("pregunta") or ""), hilo=int(hilo) if hilo else None,
                                modelo=modelo, a_peticion=aprobada and bool(modelo), a_fondo=True,
                                contexto=str(params.get("contexto") or ""))
        if r.get("error"):
            raise ValueError(r["error"])
        if not r.get("modelo"):
            return r.get("nota") or "ya estaba encargada"       # ya en la cola o corriendo
        # Encolada, comprobado: `encargar` sólo dice «encargado» tras dejarla en la cola (regla 17).
        # Lo lee él en Pendientes y el modelo en `auto`: dicho para los dos.
        return (f"encargada a fondo con {r['modelo']}: tarda hasta {investigar.TOPE_S_A_FONDO // 60} min y el "
                "resultado llega a este chat, con las opciones y sus enlaces")


ACCIONES = [InvestigarAFondo()]
