# Noctis

Vigia a tela do jogo por reconhecimento de imagem e executa fluxos (Morte, Boss, Mapa e Suporte).
É a antiga ferramenta "Bandeira" com outro nome, tela nova e código organizado. As regras são as mesmas, mais as da zona segura e do horário de boss.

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
- **Regras**: quando cada fluxo dispara e o que ele faz. A ordem dos fluxos é a prioridade (▲ ▼); a tabela abaixo é a ordem padrão.
- **Ajustes**: programa do jogo, área de busca, tempos e teclas.

Clique em **Salvar** para gravar o que mudou em Regras e Ajustes.

## Regras

| Prioridade | Fluxo | Dispara quando | Faz |
|---|---|---|---|
| 1 | Morte | "Reviver na Base" ou o caixão aparece | caixão, Recuperar, Confirmar, até não sobrar lápide |
| 2 | Mapa | a bandeira aparece no radar | não clica nela: aperta 1 e roda o Suporte |
| 3 | Suporte | a faixa "Modo de Suporte" falta por 5 s, com o botão de menu na tela | menu, Modo de Suporte, 5, mapa, Executar, confere a faixa |

Regras fixas, que valem com qualquer configuração:

1. Trocar de mapa é sempre: tecla da base, espera chegar, espera mais 10 s na base (Ajustes), recolher lápides, próximo mapa.
   Se já estava na base, não teleporta e segue sem esperar.
2. O mapa muda a cada teleporte, na ordem da lista do passo `rodizio`.
   Se o mapa da vez não estiver na tela (já selecionado, por exemplo), escolhe o próximo da lista em vez de dar erro.
3. Qualquer erro leva à troca de mapa.
4. Se o suporte sair sozinho, ele é reativado no mesmo mapa, sem ir à base. Carregamento ou janela por cima não conta
   como saída, a não ser que dure mais de 30 s. Se a faixa estiver na tela, nenhum fluxo de erro começa.
5. Um fluxo de prioridade maior interrompe o que estiver rodando.
6. A cor da árvore diz a zona: **verde** (`base.png`) é a base, zona segura; **dourada** (`hostil.png`) é mapa hostil. Na base:
   - gente no mapa é ignorada, então ele não fica apertando a tecla da base;
   - o suporte continua sendo conferido e é reativado se sair;
   - ao fugir, ele aperta a tecla, espera a árvore aparecer (até 20 s) e segue o fluxo. Se já estiver lá, não aperta.
     Se a árvore dourada continuar na tela (teleporte cortado por ataque ou CC), aperta de novo a cada 4 s e insiste
     por até 2 min, sem abrir o menu dentro do mapa hostil. Na fuga, a bandeira só confirma que há alguém no radar: não clica nela, aperta 1 na hora.
     Morrer no caminho é percebido pelo caixão, e a Morte assume na hora.
7. No boss: o ícone **vermelho**, "Incursionando" (`boss.png`), diz que já está nele. Por 10 min (Ajustes) nenhum outro fluxo
   roda: não foge, não reativa o suporte, não troca de mapa e não vai à base por erro. Só a Morte continua. O tempo conta
   da chegada ou do clique em ir, não recomeça se morrer e voltar, e depois os outros fluxos seguem.
   Exceção: com a árvore **dourada** na tela, ele não está onde o boss nasce, então pode fugir.
8. Ir ao boss (fluxo Boss): o ícone **branco**, "Incursão" (`incursao.png` ou `ir_boss.png`), diz que está fora do boss.
   Clica para ir, até 3 vezes se não pegar, e tenta de novo depois de 30 s se o ícone branco continuar ou voltar.
   Branco e vermelho têm o mesmo desenho: quem decide é a cor.
   A caveira com **calendário** (`menu_boss.png`) é só o menu de horários: fica sempre na tela e é ignorada.
9. Ao ativar o suporte, espera chegar no mapa (árvore dourada) e mais 5 s para o radar atualizar antes de poder fugir
   (Ajustes). Se não reconhecer a árvore, volta a vigiar em até 20 s.
10. O clique só sai com a imagem parada por 0,12 s, para não errar enquanto o menu desliza.
11. Página da build: quando entra no boss e o ícone **vermelho** (temporizador) aparece, aperta **7** (build de dano, letra A,
   `build_boss.png`). Quando sai, ou o tempo acaba, aperta **9** (build de farmar, do suporte, letra C, `build_farm.png`).
   Só aperta se a letra na tela não for a certa e confere depois; se não mudar em 3 tentativas, avisa e espera 30 s.
   O ícone precisa sumir por 10 s para contar como saída. As teclas ficam em Ajustes; vazias, ele não troca de build.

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
| `base\|0` | vai à base, espera chegar e conta o teleporte |
| `rodizio\|a.png,b.png@tp/1` | clica no mapa da vez |
| `boss\|incursao.png` | clica para ir ao boss e começa a contar o tempo |
| `clicarxy\|640,360` | clica numa posição do jogo |

## Dados

Configuração, contador de teleportes e imagens ficam em `%APPDATA%\Noctis`.
Na primeira abertura, o Noctis copia os dados de `%APPDATA%\Bandeira`, sem apagar os antigos.
A cada erro, a tela do jogo é guardada na subpasta `erros` (só neste PC, as 20 mais recentes).
Resoluções: as imagens são recortadas com o jogo em 1080 de altura. Em outra resolução, o Noctis procura cada imagem
no tamanho proporcional à altura da janela do jogo (720p = 67%, 1440p = 133%). Se alguma não for achada (textos finos
como a faixa do suporte perdem detalhe), recorte de novo com o jogo nessa resolução e cole: ela fica em `img\<altura>p`
(ex.: `img\720p`), vale só nessa resolução e não muda as imagens do PC.
O log também é gravado em `logs\noctis-AAAA-MM-DD.log` (os 7 dias mais recentes), para consultar depois de fechar.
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
  testes\test_regras.py  confere as regras com o jogo simulado
```

`test_regras.py` trava o build se uma regra mudar sem querer. As funções mudadas de propósito
ficam listadas em `ALTERADAS`, no próprio teste.

Dependências: Python 3, `opencv-python`, `numpy` e `pyinstaller`.

Automação pode violar os termos do jogo e levar a banimento. Use por sua conta.
