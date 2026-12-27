"""Fontes de áudio: um programa específico, todo o som do PC ou um microfone."""

import ctypes
import logging
import os
import sys
import threading

sys.coinit_flags = 0  # COM multithread; precisa vir antes do comtypes

import comtypes
import psutil
import pyaudiowpatch as pyaudio
from comtypes import COMMETHOD, GUID, HRESULT, COMObject, IUnknown
from pycaw.pycaw import (
    AudioUtilities,
    IAudioClient,
    IAudioMeterInformation,
    IAudioSessionControl2,
    IAudioSessionManager2,
)
from pycaw.api.audioclient.depend import WAVEFORMATEX

VOLUME_AUDIVEL = 0.003

# Serviços e drivers que apenas repassam o som de outros programas.
IGNORADOS = {
    "svchost.exe", "audiodg.exe", "amdrsserv.exe", "boom3d.exe", "nvcontainer.exe",
    "rtkauduservice64.exe", "tradutoraovivo.exe", "obs64.exe",
}  # fmt: skip
NOMES = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "opera.exe": "Opera",
    "brave.exe": "Brave",
    "vlc.exe": "VLC",
    "msedgewebview2.exe": "Aplicativo web (WebView)",
}


def nome_amigavel(executavel):
    base = executavel[:-4] if executavel.lower().endswith(".exe") else executavel
    return NOMES.get(executavel.lower(), base[:1].upper() + base[1:])


def _processo_raiz(processo):
    """Sobe até o processo principal: navegadores tocam o som em um processo filho."""
    nome = processo.name().lower()
    while True:
        try:
            pai = processo.parent()
            if pai is None or pai.name().lower() != nome:
                return processo.pid
        except psutil.Error:
            return processo.pid
        processo = pai


def listar_programas():
    """Retorna {nome: (pid principal, volume atual)} dos programas com áudio aberto."""
    programas = {}
    dispositivos = AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(0, 1)
    for i in range(dispositivos.GetCount()):
        try:
            gerente = (
                dispositivos.Item(i)
                .Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None)
                .QueryInterface(IAudioSessionManager2)
            )
            sessoes = gerente.GetSessionEnumerator()
            quantidade = sessoes.GetCount()
        except comtypes.COMError:
            continue
        for j in range(quantidade):
            try:
                controle = sessoes.GetSession(j).QueryInterface(IAudioSessionControl2)
                pid = controle.GetProcessId()
                if pid in (0, os.getpid()):
                    continue
                processo = psutil.Process(pid)
                executavel = processo.name()
                if executavel.lower() in IGNORADOS:
                    continue
                volume = controle.QueryInterface(IAudioMeterInformation).GetPeakValue()
                raiz = _processo_raiz(processo)
            except (comtypes.COMError, psutil.Error):
                continue
            nome = nome_amigavel(executavel)
            anterior = programas.get(nome)
            if anterior is None or volume > anterior[1]:
                programas[nome] = (raiz, volume)
    return programas


def listar_microfones():
    """Retorna {nome: índice} dos microfones, com o padrão primeiro."""
    pa = pyaudio.PyAudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        padrao = wasapi["defaultInputDevice"]
        microfones = [
            d
            for d in (pa.get_device_info_by_index(i) for i in range(pa.get_device_count()))
            if d["hostApi"] == wasapi["index"]
            and d["maxInputChannels"] > 0
            and not d.get("isLoopbackDevice")
        ]
        microfones.sort(key=lambda d: d["index"] != padrao)
        return {d["name"]: d["index"] for d in microfones}
    except OSError:
        return {}
    finally:
        pa.terminate()


class FonteDispositivo:
    """Microfone (índice informado) ou todo o som do PC (índice None)."""

    def __init__(self, indice, receber):
        self.pa = pyaudio.PyAudio()
        self.fluxo = None
        try:
            info = (
                self.pa.get_default_wasapi_loopback()
                if indice is None
                else self.pa.get_device_info_by_index(indice)
            )
            self.canais = int(info["maxInputChannels"])
            self.taxa = int(info["defaultSampleRate"])

            def ao_receber(dados, _quadros, _tempo, _estado):
                receber(dados)
                return None, pyaudio.paContinue

            self.fluxo = self.pa.open(
                format=pyaudio.paInt16,
                channels=self.canais,
                rate=self.taxa,
                input=True,
                input_device_index=info["index"],
                frames_per_buffer=self.taxa // 10,
                stream_callback=ao_receber,
            )
        except Exception:
            self.fechar()
            raise

    def ativa(self):
        return self.fluxo.is_active()

    def fechar(self):
        if self.fluxo is not None:
            self.fluxo.close()
            self.fluxo = None
        self.pa.terminate()


# --- Captura por programa (Windows 10 2004 ou mais novo) ---


class _Operacao(IUnknown):
    _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "GetActivateResult",
            (["in"], ctypes.POINTER(ctypes.c_long), "resultado"),
            (["in"], ctypes.POINTER(ctypes.POINTER(IUnknown)), "interface"),
        )
    ]


class _AvisoConclusao(IUnknown):
    _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "ActivateCompleted", (["in"], ctypes.POINTER(_Operacao), "operacao")
        )
    ]


class _ObjetoAgil(IUnknown):
    _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
    _methods_ = []


class _Captura(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")  # IAudioCaptureClient
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "GetBuffer",
            (["in"], ctypes.POINTER(ctypes.c_void_p), "dados"),
            (["in"], ctypes.POINTER(ctypes.c_uint32), "quadros"),
            (["in"], ctypes.POINTER(ctypes.c_uint32), "sinais"),
            (["in"], ctypes.c_void_p, "posicao"),
            (["in"], ctypes.c_void_p, "relogio"),
        ),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], ctypes.c_uint32, "quadros")),
        COMMETHOD(
            [], HRESULT, "GetNextPacketSize", (["in"], ctypes.POINTER(ctypes.c_uint32), "quadros")
        ),
    ]


class _Conclusao(COMObject):
    _com_interfaces_ = [_AvisoConclusao, _ObjetoAgil]

    def __init__(self):
        super().__init__()
        self.evento = threading.Event()

    def ActivateCompleted(self, _operacao):
        self.evento.set()
        return 0


class _Parametros(ctypes.Structure):
    _fields_ = [("tipo", ctypes.c_int), ("pid", ctypes.c_uint32), ("modo", ctypes.c_int)]


class _Variante(ctypes.Structure):  # PROPVARIANT com VT_BLOB
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("reservado", ctypes.c_ushort * 3),
        ("tamanho", ctypes.c_ulong),
        ("dados", ctypes.c_void_p),
    ]


class FontePrograma:
    """Captura somente o som de um programa e de seus processos filhos."""

    canais = 2
    taxa = 48000

    def __init__(self, pid, receber):
        self.pid = pid
        self.receber = receber
        self.parar = threading.Event()
        self.pronta = threading.Event()
        self.erro = None
        self.tarefa = threading.Thread(target=self._executar, daemon=True)
        self.tarefa.start()
        if not self.pronta.wait(10):
            self.parar.set()
            raise RuntimeError("O Windows não respondeu ao pedido de captura.")
        if self.erro:
            raise RuntimeError(f"Não foi possível ouvir o programa: {self.erro}")

    def ativa(self):
        return self.tarefa.is_alive() and psutil.pid_exists(self.pid)

    def fechar(self):
        self.parar.set()
        self.tarefa.join(2)

    def _executar(self):
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            self._capturar()
        except Exception as erro:
            logging.exception("Falha na captura do programa")
            self.erro = erro
        finally:
            self.pronta.set()

    def _ativar(self):
        parametros = _Parametros(1, self.pid, 0)  # captura do processo e de seus filhos
        variante = _Variante(
            65, (0, 0, 0), ctypes.sizeof(parametros), ctypes.addressof(parametros)
        )
        conclusao = _Conclusao()
        operacao = ctypes.POINTER(_Operacao)()
        ativar = ctypes.windll.Mmdevapi.ActivateAudioInterfaceAsync
        ativar.restype = HRESULT
        ativar.argtypes = [
            ctypes.c_wchar_p,
            ctypes.POINTER(GUID),
            ctypes.POINTER(_Variante),
            ctypes.POINTER(_AvisoConclusao),
            ctypes.POINTER(ctypes.POINTER(_Operacao)),
        ]
        ativar(
            "VAD\\Process_Loopback",
            ctypes.byref(IAudioClient._iid_),
            ctypes.byref(variante),
            conclusao.QueryInterface(_AvisoConclusao),
            ctypes.byref(operacao),
        )
        if not conclusao.evento.wait(5):
            raise TimeoutError("tempo esgotado")
        resultado = ctypes.c_long()
        interface = ctypes.POINTER(IUnknown)()
        operacao.GetActivateResult(ctypes.byref(resultado), ctypes.byref(interface))
        if resultado.value < 0:
            raise ctypes.WinError(resultado.value)
        return interface.QueryInterface(IAudioClient)

    def _capturar(self):
        cliente = self._ativar()
        bytes_por_quadro = self.canais * 2
        formato = WAVEFORMATEX(
            wFormatTag=1,
            nChannels=self.canais,
            nSamplesPerSec=self.taxa,
            nAvgBytesPerSec=self.taxa * bytes_por_quadro,
            nBlockAlign=bytes_por_quadro,
            wBitsPerSample=16,
            cbSize=0,
        )
        # LOOPBACK + aviso por evento + conversão automática de formato. O evento é
        # necessário: o Windows guarda só cerca de 30 ms e descarta o que não for lido.
        cliente.Initialize(
            0, 0x00020000 | 0x00040000 | 0x80000000, 2_000_000, 0, ctypes.pointer(formato), None
        )
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateEventW.restype = ctypes.c_void_p
        evento = ctypes.c_void_p(kernel32.CreateEventW(None, False, False, None))
        cliente.SetEventHandle(evento)
        captura = cliente.GetService(ctypes.byref(_Captura._iid_)).QueryInterface(_Captura)
        cliente.Start()
        self.pronta.set()
        dados, quadros, sinais = ctypes.c_void_p(), ctypes.c_uint32(), ctypes.c_uint32()
        pedacos, acumulado = [], 0
        bloco = self.taxa * bytes_por_quadro // 10
        try:
            while not self.parar.is_set():
                kernel32.WaitForSingleObject(evento, 200)
                while True:
                    captura.GetNextPacketSize(ctypes.byref(quadros))
                    if not quadros.value:
                        break
                    captura.GetBuffer(
                        ctypes.byref(dados), ctypes.byref(quadros), ctypes.byref(sinais), None, None
                    )
                    tamanho = quadros.value * bytes_por_quadro
                    mudo = sinais.value & 2
                    pedacos.append(bytes(tamanho) if mudo else ctypes.string_at(dados, tamanho))
                    acumulado += tamanho
                    captura.ReleaseBuffer(quadros.value)
                if acumulado >= bloco:
                    self.receber(b"".join(pedacos))
                    pedacos, acumulado = [], 0
        finally:
            cliente.Stop()
            kernel32.CloseHandle(evento)
