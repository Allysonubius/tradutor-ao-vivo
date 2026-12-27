"""Tradutor HY-MT com contexto, em um llama-server local (Radeon por Vulkan ou processador)."""

import ctypes
import json
import logging
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

NOMES = {
    "ar": "Arabic", "cs": "Czech", "de": "German", "en": "English", "es": "Spanish",
    "fa": "Persian", "fr": "French", "he": "Hebrew", "hi": "Hindi", "id": "Indonesian",
    "it": "Italian", "ja": "Japanese", "ko": "Korean", "nl": "Dutch", "pl": "Polish",
    "pt": "Brazilian Portuguese", "ru": "Russian", "th": "Thai", "tr": "Turkish",
    "uk": "Ukrainian", "vi": "Vietnamese", "zh": "Chinese",
}  # fmt: skip
SEM_JANELA = 0x08000000


def _encerrar_junto(processo):
    """Faz o Windows encerrar o servidor se o programa fechar de qualquer forma."""

    class Basico(ctypes.Structure):
        _fields_ = [
            ("a", ctypes.c_int64), ("b", ctypes.c_int64), ("limites", ctypes.c_uint32),
            ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", ctypes.c_uint32),
            ("f", ctypes.c_size_t), ("g", ctypes.c_uint32), ("h", ctypes.c_uint32),
        ]  # fmt: skip

    class Estendido(ctypes.Structure):
        _fields_ = [
            ("basico", Basico), ("io", ctypes.c_uint64 * 6), ("memoria", ctypes.c_size_t * 4),
        ]  # fmt: skip

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    tarefa = ctypes.c_void_p(kernel32.CreateJobObjectW(None, None))
    info = Estendido()
    info.basico.limites = 0x2000  # KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(tarefa, 9, ctypes.byref(info), ctypes.sizeof(info))
    ok = ok and kernel32.AssignProcessToJobObject(tarefa, ctypes.c_void_p(int(processo._handle)))
    if not ok:
        logging.warning("Não foi possível vincular o tradutor ao programa")
    return tarefa  # precisa continuar aberta enquanto o programa roda


class TradutorContexto:
    def __init__(self, executavel, modelo):
        self.chave = secrets.token_hex(16)
        self.trava = threading.Lock()
        self.processo = None
        for camadas in ("99", "0"):  # placa de vídeo; se falhar, processador
            if self._iniciar(executavel, modelo, camadas):
                return
        raise RuntimeError("o tradutor principal não iniciou")

    def _iniciar(self, executavel, modelo, camadas):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            porta = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{porta}"
        comando = [
            str(executavel), "-m", str(modelo), "-ngl", camadas, "-c", "4096", "-np", "2",
            "--host", "127.0.0.1", "--port", str(porta), "--api-key", self.chave, "--no-webui",
        ]  # fmt: skip
        if camadas == "0":
            comando += ["-dev", "none", "-t", "6"]
        self.processo = subprocess.Popen(
            comando,
            cwd=str(executavel.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=SEM_JANELA,
        )
        self.tarefa = _encerrar_junto(self.processo)
        limite = time.monotonic() + 60
        while time.monotonic() < limite and self.processo.poll() is None:
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=1):
                    self._pedir("Translate the following segment into English.\n\nOi", 8)
                    return True
            except (OSError, ValueError, KeyError):
                time.sleep(0.2)
        logging.warning("O tradutor principal não iniciou com -ngl %s", camadas)
        self.fechar()
        return False

    def ativo(self):
        return self.processo is not None and self.processo.poll() is None

    def fechar(self):
        if self.ativo():
            self.processo.kill()

    @staticmethod
    def aceita(origem, destino):
        return origem in NOMES and destino in NOMES

    def traduzir(self, texto, destino="pt", contexto=""):
        limite = min(700, 40 + len(texto))
        alvo = NOMES[destino]
        if contexto:
            resposta, completa = self._pedir(
                f"{contexto}\n参考上面的信息，把下面的文本翻译成{alvo}，"
                f"注意不需要翻译上文，也不要额外解释：\n{texto}",
                limite,
            )
            if completa and not self._vazou(texto, resposta):
                return resposta
        resposta, _ = self._pedir(
            f"Translate the following segment into {alvo}, without additional explanation."
            f"\n\n{texto}",
            limite,
        )
        return resposta or None

    @staticmethod
    def _vazou(texto, resposta):
        """O modelo às vezes repete o contexto: a resposta fica longa demais."""
        return not resposta or len(resposta) > 1.7 * len(texto) + 25

    def _pedir(self, conteudo, limite):
        dados = json.dumps(
            {
                "messages": [{"role": "user", "content": conteudo}],
                "temperature": 0,
                "repeat_penalty": 1.05,
                "max_tokens": limite,
            }
        ).encode()
        pedido = urllib.request.Request(
            self.url + "/v1/chat/completions",
            dados,
            {"Content-Type": "application/json", "Authorization": f"Bearer {self.chave}"},
        )
        with urllib.request.urlopen(pedido, timeout=40) as r:
            escolha = json.load(r)["choices"][0]
        texto = " ".join(escolha["message"]["content"].split())
        return texto, escolha["finish_reason"] == "stop"
