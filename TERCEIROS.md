# Componentes de terceiros

Os modelos não fazem parte deste repositório nem do `.exe`: o programa os baixa das fontes abaixo na primeira execução.

| Componente | Fonte | Licença |
|---|---|---|
| HY-MT 1.5 1.8B | [tencent/HY-MT1.5-1.8B-GGUF](https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF) | Tencent HY Community License |
| NLLB-200 600M | [JustFrederik/nllb-200-distilled-600M-ct2-int8](https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8) | CC BY-NC 4.0 |
| Parakeet TDT 0.6B v3 (NVIDIA) | [istupakov/parakeet-tdt-0.6b-v3-onnx](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) | CC BY 4.0 |
| GigaAM v3 | [istupakov/gigaam-v3-onnx](https://huggingface.co/istupakov/gigaam-v3-onnx) | MIT |
| Whisper base e small | [Systran](https://huggingface.co/Systran) | MIT |
| GTCRN | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | Consulte o projeto original |
| llama.cpp | [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT |

## Restrições importantes

- **HY-MT 1.5:** a licença não se aplica na União Europeia, no Reino Unido e na Coreia do Sul. O uso nesses lugares não é autorizado.
- **NLLB-200:** somente uso não comercial.

As bibliotecas Python usadas estão em `requirements.txt`, cada uma com a própria licença.
