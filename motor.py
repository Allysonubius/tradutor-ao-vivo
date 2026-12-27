"""Motor do tradutor: ouve uma fonte de áudio, reconhece a fala e traduz para português."""

import logging
import os
import queue
import re
import sys
import threading
import time
import urllib.request
import zipfile
import hashlib
from collections import deque
from pathlib import Path

# Com pythonw não existe console; bibliotecas que escrevem em stderr falhariam.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import av
import onnx_asr
import onnxruntime
import ctranslate2
import numpy as np
from deep_translator import GoogleTranslator
from deep_translator.exceptions import TooManyRequests
from faster_whisper import WhisperModel
from faster_whisper.vad import VadOptions, get_speech_timestamps
from huggingface_hub import snapshot_download
from tokenizers import Tokenizer

import captura
from filtro_voz import FiltroVoz
from servidor_llm import TradutorContexto


def _pasta_de_dados():
    """Modelos, preferências e log: ao lado do programa ou, para o .exe em .dist, um nível acima."""
    pasta = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    if not (pasta / "modelos").is_dir() and (pasta.parent / "modelos").is_dir():
        return pasta.parent
    return pasta


PASTA = _pasta_de_dados()

TAXA = 16000
PAUSA_FIM_FALA = 0.5  # segundos de silêncio que encerram uma frase
DURACAO_MAXIMA = 9.0  # corta falas contínuas para a legenda não atrasar
FALA_MINIMA_PARCIAL = 1.0  # segundos de fala antes da primeira legenda provisória
FRASES_PARA_TROCAR_IDIOMA = 3  # seguidas, no automático, até aceitar um novo idioma
FALA_CURTA = 2.0  # segundos; abaixo disso, a detecção de idioma é pouco confiável
CONVERSA_RECENTE = 8  # segundos desde a última fala aceita
VALIDADE_CONTEXTO = 20  # segundos: depois disso, o assunto pode ter mudado
SILENCIO_PARA_TROCAR = 4  # no automático, segundos em silêncio até ouvir outro programa
PAUSA_GOOGLE = 60  # segundos sem consultar o Google depois de uma recusa
# Metade dos núcleos físicos: a legenda provisória e a definitiva rodam em paralelo.
THREADS = max(2, (os.cpu_count() or 8) // 4)

# Repositório, revisão fixa, arquivos e tamanho de cada modelo do Hugging Face.
MODELOS_HF = {
    "base": (
        "Systran/faster-whisper-base",
        "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
        ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"],
        "145 MB",
    ),
    "small": (
        "Systran/faster-whisper-small",
        "536b0662742c02347bc0e980a01041f333bce120",
        ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"],
        "480 MB",
    ),
    "parakeet": (
        "istupakov/parakeet-tdt-0.6b-v3-onnx",
        "14bad591109f9512ad41f964d38c55b3c5d4a67e",
        [
            "config.json",
            "decoder_joint-model.int8.onnx",
            "encoder-model.int8.onnx",
            "nemo128.onnx",
            "vocab.txt",
        ],
        "670 MB",
    ),
    "gigaam": (
        "istupakov/gigaam-v3-onnx",
        "7f6d12bba540bd0b3bb1c198ad18d7e5b0f043c2",
        [
            "config.json",
            "v3_e2e_rnnt.yaml",
            "v3_e2e_rnnt_decoder.int8.onnx",
            "v3_e2e_rnnt_encoder.int8.onnx",
            "v3_e2e_rnnt_joint.int8.onnx",
            "v3_e2e_rnnt_vocab.txt",
        ],
        "230 MB",
    ),
    "nllb": (
        "JustFrederik/nllb-200-distilled-600M-ct2-int8",
        "302d78f00e6fdb50a1064059df7c392b735e9d05",
        ["config.json", "model.bin", "shared_vocabulary.txt", "tokenizer.json"],
        "650 MB",
    ),
    "hy-mt": (
        "tencent/HY-MT1.5-1.8B-GGUF",
        "265b2e615a7dc9b06c435dc878829ad99a512ba2",
        ["HY-MT1.5-1.8B-Q8_0.gguf", "License.txt"],
        "1,9 GB",
    ),
}
LLAMA_URL = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b13735/"
    "llama-b13735-bin-win-vulkan-x64.zip"
)
LLAMA_SHA256 = "846bee5b71f06f9b371939bba1d1abcda13944891eb5d7abe24ca66ba386514e"

# Idiomas do Parakeet v3; os demais usam o Whisper.
IDIOMAS_PARAKEET = set(
    "bg cs da de el en es et fi fr hr hu it lt lv mt nl pl pt ro ru sk sl sv uk".split()
)
# Línguas que a detecção confunde: uma não é tratada como "outro idioma" da outra.
PARENTES = [{"ru", "uk", "be"}, {"es", "gl", "ca"}, {"no", "nn", "da", "sv"}, {"cs", "sk"},
            {"hr", "sr", "bs", "sl"}]  # fmt: skip
# Frases que os modelos inventam quando só há música ou ruído.
INVENTADAS = re.compile(
    r"субтитры|продолжение следует|dimatorzok|спасибо за просмотр|"
    r"thanks? (you )?for watching|subtitles by|amara\.org|legendas pela comunidade",
    re.IGNORECASE,
)
GTCRN_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speech-enhancement-models/gtcrn_simple.onnx"
)
IDIOMAS = {
    "Automático": None,
    "Inglês": "en",
    "Espanhol": "es",
    "Russo": "ru",
    "Ucraniano": "uk",
    "Japonês": "ja",
    "Coreano": "ko",
    "Chinês": "zh",
    "Francês": "fr",
    "Alemão": "de",
    "Italiano": "it",
}
NOMES_IDIOMAS = {codigo: nome.lower() for nome, codigo in IDIOMAS.items() if codigo}
NOMES_IDIOMAS["pt"] = "português"

# Código do Whisper -> código do NLLB.
CODIGOS_NLLB = {
    "ar": "arb_Arab", "be": "bel_Cyrl", "bg": "bul_Cyrl", "ca": "cat_Latn",
    "cs": "ces_Latn", "da": "dan_Latn", "de": "deu_Latn", "el": "ell_Grek",
    "en": "eng_Latn", "es": "spa_Latn", "et": "est_Latn", "fa": "pes_Arab",
    "fi": "fin_Latn", "fr": "fra_Latn", "gl": "glg_Latn", "he": "heb_Hebr",
    "hi": "hin_Deva", "hr": "hrv_Latn", "hu": "hun_Latn", "id": "ind_Latn",
    "it": "ita_Latn", "ja": "jpn_Jpan", "ka": "kat_Geor", "kk": "kaz_Cyrl",
    "ko": "kor_Hang", "lt": "lit_Latn", "lv": "lvs_Latn", "nl": "nld_Latn",
    "no": "nob_Latn", "pl": "pol_Latn", "pt": "por_Latn", "ro": "ron_Latn", "ru": "rus_Cyrl",
    "sk": "slk_Latn", "sl": "slv_Latn", "sr": "srp_Cyrl", "sv": "swe_Latn",
    "th": "tha_Thai", "tl": "tgl_Latn", "tr": "tur_Latn", "uk": "ukr_Cyrl",
    "vi": "vie_Latn", "zh": "zho_Hans",
}  # fmt: skip


class Modelos:
    """Carrega cada modelo uma única vez, quando necessário, e baixa os que faltarem."""

    def __init__(self):
        self.trava = threading.RLock()
        self.detector = self.nllb = self.principal = None
        self.ouvintes = {}

    def carregar(self, avisar=lambda mensagem: None, idioma=None):
        """Prepara a tradução ao vivo; `idioma` adianta o modelo de fala dele."""
        with self.trava:
            self.carregar_tradutores(avisar)
            if self.detector is None:
                self.detector = self._whisper("base", avisar)
            self.ouvinte(idioma or "en", avisar)

    def carregar_tradutores(self, avisar=lambda mensagem: None):
        with self.trava:
            avisar("Preparando...")
            if self.nllb is None:
                self.nllb = TradutorLocal(self._pasta("nllb", avisar))
            if self.principal is None or not self.principal.ativo():
                try:
                    pasta = self._pasta("hy-mt", avisar)
                    self.principal = TradutorContexto(
                        self._llama(avisar), pasta / MODELOS_HF["hy-mt"][2][0]
                    )
                except Exception:
                    # Sem ele, o programa continua com o tradutor leve.
                    logging.exception("Tradutor principal indisponível")
                    self.principal = None

    def ouvinte(self, idioma, avisar=lambda mensagem: None):
        """Modelo de fala mais preciso para o idioma: função (áudio) -> texto."""
        if idioma == "ru":
            nome = "gigaam"
        else:
            nome = "parakeet" if idioma in IDIOMAS_PARAKEET else "small"
        with self.trava:
            if nome not in self.ouvintes:
                if nome == "small":
                    modelo = self._whisper(nome, avisar)
                    self.ouvintes[nome] = lambda audio, codigo: _ouvir_whisper(modelo, audio, codigo)
                else:
                    self.ouvintes[nome] = self._onnx(nome, avisar)
            ouvir = self.ouvintes[nome]
        return lambda audio: ouvir(audio, idioma)

    def _onnx(self, nome, avisar):
        opcoes = onnxruntime.SessionOptions()
        opcoes.intra_op_num_threads = THREADS
        modelo = onnx_asr.load_model(
            {"parakeet": "nemo-parakeet-tdt-0.6b-v3", "gigaam": "gigaam-v3-e2e-rnnt"}[nome],
            str(self._pasta(nome, avisar)),
            quantization="int8",
            sess_options=opcoes,
            providers=["CPUExecutionProvider"],
        )
        return lambda audio, _idioma: modelo.recognize(audio, sample_rate=TAXA).strip()

    def _whisper(self, nome, avisar):
        pasta = self._pasta(nome, avisar)
        return WhisperModel(str(pasta), device="cpu", compute_type="int8", cpu_threads=THREADS)

    @staticmethod
    def _pasta(nome, avisar):
        repositorio, revisao, arquivos, tamanho = MODELOS_HF[nome]
        pasta = PASTA / "modelos" / nome
        if not all((pasta / a).exists() for a in arquivos):
            avisar(f"Baixando modelo, {tamanho} (só na primeira vez)...")
            snapshot_download(
                repositorio, revision=revisao, local_dir=str(pasta), allow_patterns=arquivos
            )
        return pasta

    @staticmethod
    def _llama(avisar):
        pasta = PASTA / "modelos" / "llama"
        executavel = pasta / "llama-server.exe"
        if not executavel.exists():
            avisar("Baixando o executor do tradutor, 31 MB...")
            pasta.mkdir(parents=True, exist_ok=True)
            pacote = pasta / "llama.zip"
            urllib.request.urlretrieve(LLAMA_URL, pacote)
            if hashlib.sha256(pacote.read_bytes()).hexdigest() != LLAMA_SHA256:
                pacote.unlink()
                raise RuntimeError("o arquivo do llama.cpp veio corrompido")
            with zipfile.ZipFile(pacote) as z:
                z.extractall(pasta)
            pacote.unlink()
        return executavel

    @staticmethod
    def filtro_voz():
        caminho = PASTA / "modelos" / "voz" / "gtcrn_simple.onnx"
        if not caminho.exists():
            caminho.parent.mkdir(parents=True, exist_ok=True)
            temporario = caminho.with_suffix(".parcial")
            urllib.request.urlretrieve(GTCRN_URL, temporario)
            temporario.replace(caminho)
        return FiltroVoz(caminho)

    def fechar(self):
        if self.principal is not None:
            self.principal.fechar()


def _ouvir_whisper(modelo, audio, idioma):
    segmentos, _ = modelo.transcribe(
        audio,
        language=idioma,
        beam_size=1,
        condition_on_previous_text=False,
        without_timestamps=True,
    )
    # Descarta trechos que o próprio modelo considera ruído ou repetição sem sentido.
    return " ".join(
        s.text.strip()
        for s in segmentos
        if s.avg_logprob > -1.2 and s.compression_ratio < 2.4 and s.no_speech_prob < 0.8
    ).strip()


class TradutorLocal:
    """Tradução para português no próprio PC, com o modelo NLLB."""

    def __init__(self, pasta):
        self.tokenizador = Tokenizer.from_file(str(pasta / "tokenizer.json"))
        self.modelo = ctranslate2.Translator(
            str(pasta), device="cpu", compute_type="int8", intra_threads=THREADS
        )

    def traduzir(self, texto, idioma, destino="pt"):
        codigo, alvo = CODIGOS_NLLB.get(idioma), CODIGOS_NLLB.get(destino)
        if codigo is None or alvo is None:
            return None
        # O modelo pode omitir frases quando recebe várias de uma vez.
        frases = [f for f in re.split(r"(?<=[.!?…])\s+|(?<=[。！？])", texto) if f.strip()]
        entradas = [
            [codigo, *self.tokenizador.encode(f, add_special_tokens=False).tokens, "</s>"]
            for f in frases
        ]
        resultados = self.modelo.translate_batch(
            entradas,
            target_prefix=[[alvo]] * len(entradas),
            beam_size=2,
            max_decoding_length=128,
            no_repeat_ngram_size=4,
        )
        partes = []
        for resultado in resultados:
            ids = [self.tokenizador.token_to_id(t) for t in resultado.hypotheses[0][1:]]
            partes.append(self.tokenizador.decode(ids, skip_special_tokens=True).strip())
        return " ".join(" ".join(partes).split()) or None


class Separador:
    """Acumula áudio, devolve frases completas e expõe a fala em andamento.

    A fala é localizada no som original, porque o filtro de voz transforma parte da
    música em algo parecido com fala. O que segue para o reconhecimento é o som filtrado.
    """

    def __init__(self, filtro=None):
        self.filtro = filtro
        self.buffer = np.zeros(0, np.float32)
        self.limpo = np.zeros(0, np.float32)
        self.novas = 0
        self.parcial = None
        self.opcoes = VadOptions(
            min_speech_duration_ms=250, min_silence_duration_ms=300, speech_pad_ms=100
        )

    def adicionar(self, amostras):
        self.parcial = None
        self.buffer = np.concatenate([self.buffer, amostras])
        if self.filtro:
            self.limpo = np.concatenate([self.limpo, self.filtro.processar(amostras)])
        self.novas += len(amostras)
        if self.novas < TAXA * 0.2:
            return None
        self.novas = 0

        falas = get_speech_timestamps(self.buffer, self.opcoes)
        if not falas:
            self._descartar(max(0, len(self.buffer) - TAXA // 2))
            return None

        total = len(self.buffer)
        inicio, fim = falas[0]["start"], falas[-1]["end"]
        if total - fim >= PAUSA_FIM_FALA * TAXA:
            corte = fim
        elif total - inicio >= DURACAO_MAXIMA * TAXA:
            # Prefere cortar em uma pausa a cortar no meio de uma palavra, mas só se ela
            # não for cedo demais: isso geraria fragmentos em sequência e encheria a fila.
            minimo = inicio + DURACAO_MAXIMA * TAXA / 2
            corte = max((f["end"] for f in falas[:-1] if f["end"] >= minimo), default=total)
        else:
            if fim - inicio >= FALA_MINIMA_PARCIAL * TAXA:
                self.parcial = self._trecho(inicio, fim)
            return None
        frase = self._trecho(inicio, corte)
        self._descartar(corte)
        return frase

    def _trecho(self, inicio, fim):
        return (self.limpo if self.filtro else self.buffer)[inicio:fim]

    def _descartar(self, quantidade):
        if self.filtro:
            # O filtro entrega blocos inteiros e pode estar alguns milissegundos atrás.
            quantidade = min(quantidade, len(self.limpo))
            self.limpo = self.limpo[quantidade:]
        self.buffer = self.buffer[quantidade:]


class GuardaIdioma:
    """Mantém a tradução em um só idioma e barra falas em outros."""

    def __init__(self, fixo=None):
        self.fixo = fixo
        self.atual = fixo
        self.rival = None
        self.seguidas = 0

    def avaliar(self, probabilidades, duracao=9.0, conversa=False, definitiva=True):
        """Retorna (idioma a usar ou None para ignorar, outro idioma detectado ou None).

        `conversa` indica que houve fala aceita há pouco. Falas curtas são difíceis de
        identificar e, sem essa pista, um som musical passaria por fala.
        """
        detectado, certeza = max(probabilidades, key=lambda p: p[1])
        if self.atual is None:
            if certeza < 0.5:
                return None, None  # som ou fala confusa: ainda não dá para escolher
            if definitiva and certeza >= 0.6:
                self.atual = detectado
            return detectado, None

        familia = {self.atual}.union(*(g for g in PARENTES if self.atual in g))
        esperada = sum(p for idioma, p in probabilidades if idioma in familia)
        outro = certeza >= 0.7 and detectado not in familia
        curta = duracao < FALA_CURTA
        if not outro and (esperada >= 0.15 or (curta and conversa)):
            if definitiva:
                self.rival, self.seguidas = None, 0
            return self.atual, None
        if not outro:
            return None, None  # som sem idioma claro

        if self.fixo is None and definitiva and not curta:
            self.seguidas = self.seguidas + 1 if detectado == self.rival else 1
            self.rival = detectado
            if self.seguidas >= FRASES_PARA_TROCAR_IDIOMA:
                self.atual, self.rival, self.seguidas = detectado, None, 0
                return detectado, None
        return None, detectado


class Google:
    """Google Tradutor, com pausa depois de uma recusa."""

    CODIGOS = {"zh": "zh-CN", "he": "iw"}

    def __init__(self):
        self.liberado_em = 0.0

    def traduzir(self, texto, origem="auto", destino="pt"):
        if time.monotonic() < self.liberado_em:
            return None
        try:
            tradutor = GoogleTranslator(
                source=self.CODIGOS.get(origem, origem), target=self.CODIGOS.get(destino, destino)
            )
            return " ".join((tradutor.translate(texto) or "").split()) or None
        except TooManyRequests:
            logging.warning("O Google recusou a tradução (erro 429); usando a local")
        except Exception:
            logging.exception("Falha no Google; usando a tradução local")
        self.liberado_em = time.monotonic() + PAUSA_GOOGLE
        return None


def traduzir_local(modelos, texto, origem, destino="pt", contexto=""):
    """Usa o tradutor principal e, se ele não puder, o leve."""
    principal = modelos.principal
    if principal is not None and principal.ativo() and principal.aceita(origem, destino):
        try:
            traducao = principal.traduzir(texto, destino, contexto)
            if traducao:
                return traducao
        except Exception:
            logging.exception("Falha no tradutor principal; usando o leve")
    return modelos.nllb.traduzir(texto, origem, destino)


class Interprete:
    """Reconhece a fala e traduz para português, sem misturar idiomas."""

    def __init__(self, modelos, idioma=None, usar_google=False):
        self.modelos = modelos
        self.guarda = GuardaIdioma(idioma)
        self.google = Google() if usar_google else None
        self.contexto = deque(maxlen=3)  # (instante, idioma, texto original)
        self.vereditos = {}
        self.ultima_fala = float("-inf")

    def provisoria(self, numero, audio):
        """Legenda durante a fala: (original, tradução ou None, idioma) ou None."""
        idioma = self.vereditos.get(numero)
        if idioma is None:
            idioma, _ = self._avaliar(audio, definitiva=False)
            if idioma is None:
                return None
            self.vereditos = {numero: idioma}
        texto = self._ouvir(audio, idioma)
        if texto is None:
            return None
        # O tradutor leve basta aqui: a versão definitiva chega logo depois.
        traducao = None if idioma == "pt" else self.modelos.nllb.traduzir(texto, idioma)
        return texto, traducao, idioma

    def definitiva(self, audio, atrasado=False):
        """Retorna (legenda ou None, idioma ignorado ou None)."""
        idioma, detectado = self._avaliar(audio, definitiva=True)
        if idioma is None:
            return None, detectado
        texto = self._ouvir(audio, idioma)
        if texto is None:
            return None, None
        self.ultima_fala = time.monotonic()
        if idioma == "pt":
            return (texto, None, idioma), None

        agora = time.monotonic()
        contexto = " ".join(
            t for quando, i, t in self.contexto if i == idioma and agora - quando < VALIDADE_CONTEXTO
        )
        self.contexto.append((agora, idioma, texto))
        traducao = self.google.traduzir(texto, idioma) if self.google else None
        if traducao is None:
            if atrasado:
                # Com frases acumuladas, o tradutor leve ajuda a voltar ao tempo real.
                traducao = self.modelos.nllb.traduzir(texto, idioma)
            else:
                traducao = traduzir_local(self.modelos, texto, idioma, contexto=contexto)
        return (texto, traducao, idioma), None

    def _avaliar(self, audio, definitiva):
        return self.guarda.avaliar(
            self.modelos.detector.detect_language(audio)[2],
            duracao=len(audio) / TAXA,
            conversa=time.monotonic() - self.ultima_fala < CONVERSA_RECENTE,
            definitiva=definitiva,
        )

    def _ouvir(self, audio, idioma):
        texto = self.modelos.ouvinte(idioma)(audio)
        if not any(c.isalnum() for c in texto) or INVENTADAS.search(texto):
            return None
        return texto


class TradutorTexto:
    """Traduz texto digitado, linha por linha, entre quaisquer idiomas da lista."""

    def __init__(self, modelos):
        self.modelos = modelos
        self.google = Google()
        self.identificador = None

    def detectar(self, texto):
        if self.identificador is None:
            import py3langid

            py3langid.set_languages(["pt", *(c for c in IDIOMAS.values() if c)])
            self.identificador = py3langid.classify
        return self.identificador(texto)[0]

    def traduzir(self, texto, origem, destino, usar_google, cancelado):
        """Retorna (tradução, idioma de origem, aviso) ou None se for cancelado."""
        self.modelos.carregar_tradutores()
        origem = origem or self.detectar(texto)
        if origem == destino:
            return texto, origem, "O texto já está nesse idioma."
        linhas, aviso, anterior = [], "", ""
        for linha in texto.split("\n"):
            if cancelado():
                return None
            if not any(c.isalnum() for c in linha):
                linhas.append(linha)
                continue
            traducao = self.google.traduzir(linha, origem, destino) if usar_google else None
            if traducao is None:
                if usar_google:
                    aviso = "Google indisponível: usei a tradução local."
                traducao = traduzir_local(self.modelos, linha, origem, destino, anterior)
            linhas.append(traducao or linha)
            anterior = linha
        return "\n".join(linhas), origem, aviso


class Sessao:
    """Uma execução, do Iniciar ao Parar. Publica eventos (sessão, tipo, dado)."""

    def __init__(self, modelos, origem, idioma, usar_google, filtrar, eventos):
        """origem: ("auto",), ("pc",), ("programa", nome) ou ("microfone", índice)."""
        self.modelos = modelos
        self.origem = origem
        self.filtrar = filtrar
        self.idioma = idioma
        self.usar_google = usar_google
        self.eventos = eventos
        self.parar = threading.Event()
        self.blocos = queue.Queue()
        self.frases = queue.Queue(maxsize=4)
        self.parcial = deque(maxlen=1)  # só interessa a versão mais recente

    def iniciar(self):
        threading.Thread(target=self._proteger, args=(self._interpretar,), daemon=True).start()

    def _emitir(self, tipo, dado=None):
        self.eventos.put((self, tipo, dado))

    def _proteger(self, funcao, *argumentos):
        try:
            funcao(*argumentos)
        except Exception as erro:
            logging.exception("Erro na sessão")
            self.parar.set()
            self._emitir("erro", str(erro))

    def _interpretar(self):
        self.modelos.carregar(lambda mensagem: self._emitir("status", mensagem), self.idioma)
        if self.parar.is_set():
            return
        interprete = Interprete(self.modelos, self.idioma, self.usar_google)
        for funcao, argumentos in (
            (self._capturar, ()),
            (self._legendar_provisorias, (interprete,)),
        ):
            threading.Thread(
                target=self._proteger, args=(funcao, *argumentos), daemon=True
            ).start()
        while not self.parar.is_set():
            try:
                numero, fim_da_fala, frase = self.frases.get(timeout=0.2)
            except queue.Empty:
                continue
            legenda, ignorado = interprete.definitiva(frase, atrasado=not self.frases.empty())
            if ignorado:
                self._emitir("ignorada", ignorado)
            self._emitir("legenda", (numero, legenda, time.monotonic() - fim_da_fala))

    def _legendar_provisorias(self, interprete):
        while not self.parar.is_set():
            try:
                numero, audio = self.parcial.pop()
            except IndexError:
                time.sleep(0.05)
                continue
            legenda = interprete.provisoria(numero, audio)
            if legenda:
                self._emitir("parcial", (numero, legenda))

    def _capturar(self):
        captura.comtypes.CoInitializeEx(captura.comtypes.COINIT_MULTITHREADED)
        separador = Separador(self.modelos.filtro_voz() if self.filtrar else None)
        numero = 0
        fonte = conversor = programa = None
        ultimo_som = proxima_verificacao = time.monotonic()
        try:
            while not self.parar.is_set():
                agora = time.monotonic()
                if fonte is None or agora >= proxima_verificacao:
                    proxima_verificacao = agora + 1
                    if fonte is not None and not fonte.ativa():
                        fonte.fechar()
                        fonte = programa = None
                        if self.origem[0] in ("pc", "microfone"):
                            raise RuntimeError("O dispositivo de som foi desconectado.")
                    if fonte is None or (
                        self.origem[0] == "auto" and agora - ultimo_som > SILENCIO_PARA_TROCAR
                    ):
                        escolha = self._escolher_fonte(programa)
                        if escolha is None and fonte is None:
                            self._emitir("status", "Aguardando o som começar...")
                        elif escolha is not None:
                            if fonte is not None:
                                fonte.fechar()
                                fonte = None
                            self._esvaziar_blocos()
                            programa, abrir = escolha
                            fonte = abrir()
                            conversor = av.AudioResampler(format="s16", layout="mono", rate=TAXA)
                            ultimo_som = agora
                            self._emitir("fonte", programa)
                if fonte is None:
                    self.parar.wait(0.5)
                    continue

                audio = self._proximo_audio(conversor, fonte.canais, fonte.taxa)
                if len(audio) and np.abs(audio).max() > captura.VOLUME_AUDIVEL:
                    ultimo_som = time.monotonic()
                frase = separador.adicionar(audio)
                if frase is not None:
                    # A frase inteira também passa pelo modelo rápido, que responde antes.
                    self.parcial.append((numero, frase))
                    self._enfileirar(numero, frase)
                    numero += 1
                elif separador.parcial is not None:
                    self.parcial.append((numero, separador.parcial))
        finally:
            if fonte is not None:
                fonte.fechar()

    def _escolher_fonte(self, atual):
        """Retorna (nome, função que abre a fonte) ou None para manter como está."""
        tipo = self.origem[0]
        if tipo == "pc":
            return "todo o som do PC", lambda: captura.FonteDispositivo(None, self.blocos.put)
        if tipo == "microfone":
            indice = self.origem[1]
            return "microfone", lambda: captura.FonteDispositivo(indice, self.blocos.put)
        programas = captura.listar_programas()
        if tipo == "programa":
            nome = self.origem[1]
            if nome not in programas:
                return None
        else:
            volume, nome = max(((v, n) for n, (_, v) in programas.items()), default=(0, None))
            if volume < captura.VOLUME_AUDIVEL or nome == atual:
                return None
        pid = programas[nome][0]
        return nome, lambda: captura.FontePrograma(pid, self.blocos.put)

    def _esvaziar_blocos(self):
        while True:
            try:
                self.blocos.get_nowait()
            except queue.Empty:
                return

    def _proximo_audio(self, conversor, canais, taxa):
        try:
            dados = self.blocos.get(timeout=0.3)
        except queue.Empty:
            # O Windows não envia dados quando nada toca: isso equivale a silêncio.
            return np.zeros(int(TAXA * 0.3), np.float32)
        som = np.frombuffer(dados, np.int16).reshape(-1, canais)
        mono = som.mean(axis=1).astype(np.int16).reshape(1, -1)
        quadro = av.AudioFrame.from_ndarray(mono, format="s16", layout="mono")
        quadro.sample_rate = taxa
        partes = [q.to_ndarray().reshape(-1) for q in conversor.resample(quadro)]
        if not partes:
            return np.zeros(0, np.float32)
        return np.concatenate(partes).astype(np.float32) / 32768

    def _enfileirar(self, numero, frase):
        item = (numero, time.monotonic(), frase)
        try:
            self.frases.put_nowait(item)
        except queue.Full:
            # Descarta a frase mais antiga para continuar perto do tempo real.
            try:
                self.frases.get_nowait()
            except queue.Empty:
                pass
            self.frases.put_nowait(item)
            logging.warning("Frase descartada: o PC não está acompanhando")
