"""Una aplicación de llamadas con su audio abierto."""


class _Proceso:
    pid = 1234

    def name(self):
        return "ms-teams.exe"


class _Sesion:
    Process, State = _Proceso(), 1


class AudioUtilities:
    @staticmethod
    def GetAllSessions():
        return [_Sesion()]
