"""Filtro de voz: reduz música e ruído de fundo com o modelo GTCRN."""

import numpy as np
import onnxruntime

JANELA = 512
PASSO = 256


class FiltroVoz:
    """Processa áudio mono de 16 kHz em fluxo, com atraso de 16 ms."""

    def __init__(self, caminho):
        opcoes = onnxruntime.SessionOptions()
        opcoes.intra_op_num_threads = 1
        opcoes.inter_op_num_threads = 1
        self.sessao = onnxruntime.InferenceSession(
            str(caminho), opcoes, providers=["CPUExecutionProvider"]
        )
        self.hann = np.sqrt(np.hanning(JANELA + 1)[:-1]).astype(np.float32)
        self.reiniciar()

    def reiniciar(self):
        self.pendente = np.zeros(0, np.float32)
        self.entrada = np.zeros(JANELA, np.float32)
        self.saida = np.zeros(JANELA, np.float32)
        self.memoria = {
            "conv_cache": np.zeros((2, 1, 16, 16, 33), np.float32),
            "tra_cache": np.zeros((2, 3, 1, 1, 16), np.float32),
            "inter_cache": np.zeros((2, 1, 33, 16), np.float32),
        }

    def processar(self, amostras):
        self.pendente = np.concatenate([self.pendente, amostras])
        prontos = []
        while len(self.pendente) >= PASSO:
            bloco, self.pendente = self.pendente[:PASSO], self.pendente[PASSO:]
            prontos.append(self._quadro(bloco))
        return np.concatenate(prontos) if prontos else np.zeros(0, np.float32)

    def _quadro(self, bloco):
        self.entrada = np.concatenate([self.entrada[PASSO:], bloco])
        espectro = np.fft.rfft(self.entrada * self.hann)
        mix = np.stack([espectro.real, espectro.imag], -1).astype(np.float32)
        limpo, *memoria = self.sessao.run(None, {"mix": mix[None, :, None, :], **self.memoria})
        self.memoria = dict(zip(self.memoria, memoria))
        limpo = limpo[0, :, 0, 0] + 1j * limpo[0, :, 0, 1]
        self.saida += np.fft.irfft(limpo, JANELA).astype(np.float32) * self.hann
        pronto = self.saida[:PASSO].copy()
        self.saida = np.concatenate([self.saida[PASSO:], np.zeros(PASSO, np.float32)])
        return pronto
