# Tradutor ao vivo

Programa para Windows que ouve o som do PC e mostra legendas em português enquanto a pessoa fala. Também traduz texto. O reconhecimento e a tradução rodam no próprio computador.

## Recursos

- **Live Translate:** ouve um programa (Chrome, Discord, jogos), todo o som do PC ou o microfone.
- **Legenda na mesma janela:** o botão "Só legenda" encolhe a tela para acompanhar o vídeo, com ajuste de letra e opacidade.
- **Sem misturar idiomas:** falas em outra língua e sons sem fala são ignorados.
- **Translate:** traduz o texto digitado ou colado, com detecção de idioma.

## Como usar

1. Baixe o `TradutorAoVivo.exe` na página de releases e coloque-o em uma pasta própria.
2. Abra o programa. Na primeira vez, ele baixa cerca de 3,6 GB de modelos para a pasta `modelos`, ao lado do `.exe`.
3. Quando aparecer "Pronto.", abra **Live Translate**, escolha o que ouvir e clique em **Iniciar**.

O `.exe` não tem assinatura digital, então o Windows pode exibir um alerta do SmartScreen.

### Requisitos

- Windows 11, ou Windows 10 versão 2004 ou mais nova (necessário para ouvir um programa específico).
- Cerca de 5 GB livres em disco e 8 GB de RAM ou mais.
- Placa de vídeo com Vulkan e cerca de 2 GB de memória livre. Sem ela, a tradução usa o processador.

## Privacidade

O áudio não sai do computador. A internet é usada para baixar os modelos e, somente se você escolher a opção "Google", para enviar o **texto** a ser traduzido.

## Como funciona

| Etapa | Modelo |
|---|---|
| Identificar o idioma | Whisper base |
| Reconhecer russo | GigaAM v3 |
| Reconhecer outros idiomas europeus | Parakeet TDT 0.6B v3 |
| Reconhecer japonês, coreano, chinês e outros | Whisper small |
| Tradução durante a fala | NLLB-200 600M |
| Tradução definitiva, com contexto | HY-MT 1.5 1.8B |

Em 40 gravações de russo lido (conjunto FLEURS), o GigaAM errou 4,7% das palavras, e o Whisper base, 21,1%.

## Limitações

- A tradução ao vivo é sempre para o português.
- Gírias, música alta e várias pessoas falando juntas causam erros.
- Línguas parecidas, como russo e ucraniano, não são separadas pela trava de idioma.
- A opção "Filtrar fundo" vem desligada: com música alta, ela aumentou os erros nos testes.

## Desenvolvimento

Requer Python 3.12.

- `iniciar.bat`: cria o ambiente e abre o programa pelo código.
- `gerar_exe.bat`: gera `.dist\TradutorAoVivo.exe` (rode o `iniciar.bat` antes).

| Arquivo | Função |
|---|---|
| `tradutor.py` | Início do programa |
| `interface.py` | Menu e telas |
| `motor.py` | Separação de frases, reconhecimento, trava de idioma e tradução |
| `captura.py` | Captura de programa, PC e microfone |
| `servidor_llm.py` | Tradutor com contexto (llama.cpp) |
| `filtro_voz.py` | Filtro de ruído opcional |

## Licenças de terceiros

Os modelos têm licenças próprias, e **duas restringem o uso**: veja [TERCEIROS.md](TERCEIROS.md).
