# Noctis

Vigia a tela do jogo por reconhecimento de imagem e executa fluxos (Morte, Mapa e Suporte).
É a antiga ferramenta "Bandeira" com outro nome, tela nova e código organizado. As regras são as mesmas.

## Usar

1. Feche a Bandeira antiga, se estiver aberta. As duas não devem rodar juntas.
2. Abra `Noctis.exe` (baixe em *Releases* ou gere com `gerar_exe.ps1`). Leva alguns segundos e pode pedir permissão de administrador.
3. Deixe o jogo em primeiro plano e aperte **F9**.

| Tecla | Ação |
|---|---|
| F9 | liga e desliga |
| F8 | roda agora o fluxo escolhido em Regras |
| F10 | mostra a janela |

Fechar a janela no X encerra o programa. `Noctis.exe /bandeja` abre minimizado e `/semadmin` abre sem pedir administrador.

## Telas

- **Início**: os fluxos ao vivo, o mapa da vez e a atividade. Botão direito na atividade copia ou limpa.
- **Imagens**: todas as imagens, por regra. Recorte no jogo com Win+Shift+S, escolha a regra e clique em **Colar**.
  ⚠ marca imagem pequena ou lisa demais, que pode causar clique errado.
- **Regras**: quando cada fluxo dispara e o que ele faz. A ordem dos fluxos é a prioridade (▲ ▼).
- **Ajustes**: programa do jogo, área de busca, tempos e teclas.

Clique em **Salvar** para gravar o que mudou em Regras e Ajustes.

## Regras

| Prioridade | Fluxo | Dispara quando | Faz |
|---|---|---|---|
| 1 | Morte | "Reviver na Base" ou o caixão aparece | caixão, Recuperar, Confirmar, até não sobrar lápide |
| 2 | Mapa | a bandeira aparece | clica na bandeira e roda o Suporte |
| 3 | Suporte | a faixa "Modo de Suporte" some por 0,5 s | menu, Modo de Suporte, 5, mapa, Executar, confere a faixa |

Regras fixas, que valem com qualquer configuração:

1. Trocar de mapa é sempre: tecla da base, espera na base (Ajustes), recolher lápides, próximo mapa.
2. O mapa muda a cada teleporte, na ordem da lista do passo `rodizio`.
3. Qualquer erro leva à troca de mapa.
4. Se o suporte sair sozinho, ele é reativado no mesmo mapa, sem ir à base.
5. Um fluxo de prioridade maior interrompe o que estiver rodando.
6. O clique só sai com a imagem parada por 0,12 s, para não errar enquanto o menu desliza.

## Passos

Formato `tipo|valor|tempo em ms`. O tempo é opcional.

| Passo | Efeito |
|---|---|
| `tecla\|1` | aperta a tecla (`Space`, `F5`, `Numpad1`...) |
| `clicar\|img.png\|3000` | procura a imagem por até 3 s e clica |
| `clicaropc\|img.png` | clica se achar; se não, segue |
| `esperarimg\|img.png\|5000` | confere sem clicar |
| `esperar\|3000` | espera, sempre vigiando |
| `fluxo\|Suporte` | roda outro fluxo |
| `base\|0` | vai à base e conta o teleporte |
| `rodizio\|a.png,b.png@tp/1` | clica no mapa da vez |
| `clicarxy\|640,360` | clica numa posição do jogo |

## Dados

Configuração, contador de teleportes e imagens ficam em `%APPDATA%\Noctis`.
Na primeira abertura, o Noctis copia os dados de `%APPDATA%\Bandeira`, sem apagar os antigos.
Se houver um `config.json` ao lado do `.exe`, ele usa aquela pasta (modo portátil).

## Código

```
gerar_exe.ps1            gera o Noctis.exe (confere as regras antes)
codigo\
  Noctis.pyw             abre direto do código
  noctis\
    config.py            onde ficam os dados, fluxos padrão
    passos.py            leitura e validação dos passos, rodízio
    visao.py             reconhecimento de imagem (OpenCV)
    motor.py             a thread que vigia e as regras fixas
    nativo.py            Windows: captura, mouse, teclado, atalhos
    app.py               o que cada botão faz
    telas.py             layout
    componentes.py       cartão de fluxo, seletor de área
    tema.py              cores e estilos
  testes\test_regras.py  compara as regras com o motor original
```

`test_regras.py` trava o build se uma regra mudar. Se um dia você quiser mudar uma regra de propósito,
atualize também `testes\motor_original.txt` ou remova essa conferência do `gerar_exe.ps1`.

Dependências: Python 3, `opencv-python`, `numpy` e `pyinstaller`.

Automação pode violar os termos do jogo e levar a banimento. Use por sua conta.
