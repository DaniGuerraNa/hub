"""Los arreglos conocidos de la PC del dueño (C-0575, decisión 508).

Lista cerrada: cada arreglo es una orden de PowerShell escrita aquí, no por
el modelo. Los que no piden administrador van por `orden_pc.cambiar`; los
que sí, por `orden_pc.administrar`, la única puerta que eleva, con el aviso
de UAC de Windows en su pantalla cada vez.

🔴 Un parámetro nunca se pega a ciegas: el id de un aparato tiene que estar
en una lectura del momento (`orden_pc.leer`), así que la orden sólo puede
nombrar algo que Windows acaba de decir que existe.

Nunca aquí, ni aunque se pida: la red y sus adaptadores, Tailscale, el
cortafuegos, WSL, docker, reiniciar o apagar la PC, ni matar programas (el
Explorador es la excepción: Windows lo vuelve a arrancar solo).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import orden_pc


@dataclass(frozen=True)
class Arreglo:
    id: str
    nombre: str
    para_que: str
    admin: bool
    #: Si lleva el id de un aparato: None, "opcional" (sin él, todos los de
    #: su clase) u "obligatorio".
    aparato: str | None = None
    #: La clase de Windows de sus aparatos (`Get-PnpDevice -Class …`).
    clase: str = ""
    #: Para la clase USB: sólo los concentradores, por su nombre.
    solo_concentradores: bool = False

    @property
    def parametros(self) -> dict:
        if not self.aparato:
            return {}
        return {"aparato": {"type": "string", "description": f"InstanceId de un aparato de la clase {self.clase}"}}


ARREGLOS: dict[str, Arreglo] = {a.id: a for a in (
    Arreglo("soltar_teclas", "Soltar teclas atascadas",
            "Ctrl, Alt, Mayús o Win se quedaron «pulsadas»: todo sale raro o los atajos se disparan solos.", False),
    Arreglo("apagar_teclas_especiales", "Apagar las teclas especiales",
            "Las teclas especiales (StickyKeys) o filtro de teclas (FilterKeys) de Windows se encendieron sin querer "
            "y el teclado no responde como debe.", False),
    Arreglo("reiniciar_explorador", "Reiniciar el Explorador",
            "La barra de tareas, el menú Inicio o el escritorio se quedaron colgados.", False),
    Arreglo("reiniciar_teclados", "Reiniciar los teclados",
            "El teclado no escribe aunque está conectado.", True, "opcional", "Keyboard"),
    Arreglo("reiniciar_ratones", "Reiniciar los ratones",
            "El ratón no se mueve o no hace clic aunque está conectado.", True, "opcional", "Mouse"),
    Arreglo("reiniciar_audio", "Reiniciar el audio de Windows",
            "No suena nada, o no aparecen los altavoces o el micrófono.", True),
    Arreglo("reiniciar_concentrador_usb", "Reiniciar un concentrador USB",
            "Varios aparatos USB del mismo puerto dejaron de responder a la vez.", True, "obligatorio", "USB",
            solo_concentradores=True),
    Arreglo("reiniciar_bluetooth", "Reiniciar el Bluetooth",
            "Los cascos o el mando Bluetooth no se conectan.", True),
    Arreglo("reiniciar_impresion", "Reiniciar el servicio de impresión",
            "La impresora se quedó atascada. No borra los trabajos pendientes.", True),
    Arreglo("vaciar_dns", "Vaciar la caché de DNS",
            "Una web que ya funciona en el teléfono no abre en la PC.", True),
)}

# ─────────────────────────────── las órdenes ───────────────────────────────

# Las teclas que se sueltan: código virtual → cómo se llama. Las de la derecha
# y Win van con la marca de tecla extendida, como las manda el teclado.
_TECLAS = {0xA0: "Mayús izquierda", 0xA1: "Mayús derecha", 0xA2: "Ctrl izquierdo", 0xA3: "Ctrl derecho",
           0xA4: "Alt izquierdo", 0xA5: "Alt derecho", 0x5B: "Win izquierda", 0x5C: "Win derecha"}
_EXTENDIDAS = {0xA3, 0xA5, 0x5B, 0x5C}

_SOLTAR = (
    "Add-Type -Namespace Hub -Name Teclado -MemberDefinition '[DllImport(\"user32.dll\")] public static extern void "
    "keybd_event(byte vk, byte scan, uint flags, System.UIntPtr extra); [DllImport(\"user32.dll\")] public static "
    "extern short GetAsyncKeyState(int vk);'\n"
    "$teclas = @{ " + "; ".join(f"{vk} = '{n}'" for vk, n in _TECLAS.items()) + " }\n"
    "$extendidas = @(" + ", ".join(str(v) for v in sorted(_EXTENDIDAS)) + ")\n"
    "foreach ($vk in $teclas.Keys) { $marca = 2; if ($extendidas -contains $vk) { $marca = 3 }; "
    "[Hub.Teclado]::keybd_event([byte]$vk, 0, $marca, [UIntPtr]::Zero) }\n"
    "Start-Sleep -Milliseconds 300\n"
    "$siguen = @(foreach ($vk in $teclas.Keys) { if ([Hub.Teclado]::GetAsyncKeyState($vk) -band 0x8000) "
    "{ $teclas[$vk] } })\n"
    "if ($siguen.Count) { 'Siguen pulsadas: ' + ($siguen -join ', ') } "
    "else { 'Soltadas: ninguna de Ctrl, Alt, Mayús o Win sigue pulsada.' }"
)

# Por la API de Windows y no por el registro: el registro sólo vale al volver
# a entrar en la sesión. Se apaga el bit «encendido» y se guarda (3 =
# actualizar el perfil y avisar a las ventanas); lo demás queda como estaba.
_TECLAS_ESPECIALES = (
    "Add-Type -Namespace Hub -Name Accesibilidad -MemberDefinition '"
    "[StructLayout(LayoutKind.Sequential)] public struct Pegajosas { public uint cbSize; public uint dwFlags; } "
    "[StructLayout(LayoutKind.Sequential)] public struct Filtro { public uint cbSize; public uint dwFlags; "
    "public uint iWaitMSec; public uint iDelayMSec; public uint iRepeatMSec; public uint iBounceMSec; } "
    "[DllImport(\"user32.dll\")] public static extern bool SystemParametersInfo(uint accion, uint tam, ref Pegajosas "
    "datos, uint guardar); "
    "[DllImport(\"user32.dll\")] public static extern bool SystemParametersInfo(uint accion, uint tam, ref Filtro "
    "datos, uint guardar);'\n"
    "$p = New-Object Hub.Accesibilidad+Pegajosas; $p.cbSize = 8\n"
    "$f = New-Object Hub.Accesibilidad+Filtro; $f.cbSize = 24\n"
    "[void][Hub.Accesibilidad]::SystemParametersInfo(0x3A, 8, [ref]$p, 0)\n"
    "[void][Hub.Accesibilidad]::SystemParametersInfo(0x32, 24, [ref]$f, 0)\n"
    "$antes = 'Teclas especiales: ' + @('apagadas', 'encendidas')[$p.dwFlags -band 1] + '; filtro de teclas: ' "
    "+ @('apagado', 'encendido')[$f.dwFlags -band 1] + '.'\n"
    "$p.dwFlags = [uint32]($p.dwFlags - ($p.dwFlags -band 1))\n"
    "$f.dwFlags = [uint32]($f.dwFlags - ($f.dwFlags -band 1))\n"
    "[void][Hub.Accesibilidad]::SystemParametersInfo(0x3B, 8, [ref]$p, 3)\n"
    "[void][Hub.Accesibilidad]::SystemParametersInfo(0x33, 24, [ref]$f, 3)\n"
    "[void][Hub.Accesibilidad]::SystemParametersInfo(0x3A, 8, [ref]$p, 0)\n"
    "[void][Hub.Accesibilidad]::SystemParametersInfo(0x32, 24, [ref]$f, 0)\n"
    "'Antes: ' + $antes + ' Ahora: teclas especiales ' + @('apagadas', 'encendidas')[$p.dwFlags -band 1] "
    "+ ', filtro de teclas ' + @('apagado', 'encendido')[$f.dwFlags -band 1] + '.'"
)

# 🔴 No se vuelve a arrancar desde aquí: lo que sale de este WSL puede ser
# administrador (C-0579), y un Explorador arrancado así lo sería, con todo lo
# que se abra desde la barra de tareas. Windows lo arranca solo, con su usuario.
_EXPLORADOR = (
    "Stop-Process -Name explorer -Force\n"
    "$vuelto = $false\n"
    "foreach ($n in 1..10) { Start-Sleep -Seconds 1; if (Get-Process -Name explorer -ErrorAction SilentlyContinue) "
    "{ $vuelto = $true; break } }\n"
    "if ($vuelto) { 'El Explorador volvió a arrancar.' } else { 'El Explorador no volvió solo: pulsa Ctrl+Mayús+Esc, "
    "Archivo → Ejecutar nueva tarea y escribe explorer.' }"
)

_SERVICIOS = {
    "reiniciar_audio": ("Restart-Service -Name AudioEndpointBuilder -Force\nStart-Service -Name Audiosrv\n"
                        "Get-Service -Name AudioEndpointBuilder, Audiosrv | Format-Table -AutoSize Name, Status"),
    "reiniciar_bluetooth": "Restart-Service -Name bthserv -Force\nGet-Service -Name bthserv | Format-Table -AutoSize Name, Status",
    "reiniciar_impresion": "Restart-Service -Name Spooler -Force\nGet-Service -Name Spooler | Format-Table -AutoSize Name, Status",
    "vaciar_dns": "Clear-DnsClientCache\n'Caché de DNS vaciada.'",
}
_FIJAS = {"soltar_teclas": _SOLTAR, "apagar_teclas_especiales": _TECLAS_ESPECIALES,
          "reiniciar_explorador": _EXPLORADOR, **_SERVICIOS}

#: Lo que puede llevar el id de un aparato: el de Windows (`HID\VID_…&…\9&…`).
#: Sin comillas ni nada que cierre la cadena donde va.
_ID_APARATO = re.compile(r"[A-Za-z0-9_&\\.{}#-]{3,200}")


def arreglo(id_: str) -> Arreglo:
    a = ARREGLOS.get(str(id_ or ""))
    if not a:
        raise ValueError(f"no conozco el arreglo «{id_}»: son {', '.join(ARREGLOS)}")
    return a


def texto(id_: str, aparatos: list[str] | None = None) -> str:
    """La orden de un arreglo con esos aparatos, sin comprobar contra Windows.
    Para enseñarla; para correrla, `orden`."""
    a = arreglo(id_)
    if a.id in _FIJAS:
        return _FIJAS[a.id]
    lineas = []
    for ap in aparatos or []:
        if not _ID_APARATO.fullmatch(ap):
            raise ValueError(f"«{ap}» no parece el id de un aparato de Windows")
        lineas.append(f"pnputil.exe /restart-device '{ap}'")
    if not lineas:
        raise ValueError("no hay ningún aparato que reiniciar")
    return "\n".join(lineas)


def _lectura(clase: str) -> str:
    return f"Get-PnpDevice -Class {clase} -PresentOnly | Select-Object InstanceId, FriendlyName, Status | ConvertTo-Json"


def aparatos(id_: str) -> list[dict]:
    """Los aparatos que Windows ve AHORA para ese arreglo: `{id, nombre, estado}`.
    Lee con `orden_pc.leer` (sólo mira)."""
    a = arreglo(id_)
    if not a.clase:
        return []
    r = orden_pc.leer(_lectura(a.clase))
    try:
        datos = json.loads(r.salida.strip() or "[]")
    except ValueError:
        raise RuntimeError(f"no entendí la lista de aparatos de Windows: {r.salida[:200]}") from None
    if isinstance(datos, dict):
        datos = [datos]
    out = [{"id": str(d.get("InstanceId") or ""), "nombre": str(d.get("FriendlyName") or ""),
            "estado": str(d.get("Status") or "")} for d in datos if isinstance(d, dict) and d.get("InstanceId")]
    if a.solo_concentradores:
        out = [d for d in out if re.search(r"hub|concentrador", d["nombre"], re.I)]
    return out


def orden(id_: str, params: dict | None = None) -> str:
    """La orden de un arreglo, con su parámetro comprobado contra lo que
    Windows dice ahora. `ValueError` si no vale."""
    a = arreglo(id_)
    params = params or {}
    if not a.aparato:
        return texto(a.id)
    pedido = str(params.get("aparato") or "").strip()
    if a.aparato == "obligatorio" and not pedido:
        raise ValueError(f"«{a.nombre}» necesita saber cuál: mira los aparatos con mirar_en_pc o pregúntale")
    hay = aparatos(a.id)
    ids = [d["id"] for d in hay]
    if pedido:
        if pedido not in ids:
            raise ValueError(f"Windows no ve ahora ningún aparato «{pedido}» de la clase {a.clase}"
                             + (" que sea un concentrador" if a.solo_concentradores else "")
                             + (f": hay {', '.join(ids)}" if ids else ""))
        ids = [pedido]
    return texto(a.id, ids)


def lista() -> list[dict]:
    """Los arreglos para enseñarlos (Máquina, Confianza, la descripción para el modelo)."""
    return [{"id": a.id, "nombre": a.nombre, "para_que": a.para_que, "admin": a.admin, "aparato": a.aparato}
            for a in ARREGLOS.values()]
