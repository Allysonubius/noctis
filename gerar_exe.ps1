# Gera o Noctis como um arquivo só: Noctis.exe, nesta pasta.
#   - antes de gerar, roda o teste das regras;
#   - a configuração e as imagens em uso vão embutidas como padrão.
# Uso: powershell -ExecutionPolicy Bypass -File gerar_exe.ps1
$ErrorActionPreference = 'Stop'
$raiz     = $PSScriptRoot
$codigo   = Join-Path $raiz 'codigo'
$recursos = Join-Path $codigo 'recursos'
$obra     = Join-Path $env:TEMP 'noctis_build'
$exe      = Join-Path $raiz 'Noctis.exe'
$dados    = Join-Path $env:APPDATA 'Noctis'

py (Join-Path $codigo 'testes\test_regras.py')
if ($LASTEXITCODE -ne 0) { throw 'O teste das regras falhou: o .exe não foi gerado.' }

if (-not (Test-Path (Join-Path $recursos 'noctis.ico'))) { py (Join-Path $recursos 'criar_icone.py') }

# ---- padrão embutido: imagens do código e, por cima, a config e as imagens em uso
$padrao = Join-Path $obra 'padrao'
Remove-Item $padrao -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force (Join-Path $padrao 'img') | Out-Null
foreach ($origem in $codigo, $dados) {
    $config = Join-Path $origem 'config.json'
    if (Test-Path $config) { Copy-Item $config $padrao -Force }
    $imagens = Join-Path $origem 'img'
    if (Test-Path $imagens) { Get-ChildItem $imagens -File | Copy-Item -Destination (Join-Path $padrao 'img') -Force }
}

# ---- gera em pasta temporária; só troca o .exe atual se der certo
$saida = Join-Path $obra 'saida'
py -m PyInstaller --noconfirm --clean --onefile --windowed --name Noctis `
    --distpath $saida --workpath $obra --specpath $obra `
    --icon (Join-Path $recursos 'noctis.ico') `
    --add-data "$(Join-Path $recursos 'noctis.ico');." `
    --add-data "$padrao;padrao" `
    --version-file (Join-Path $recursos 'versao.txt') `
    --exclude-module matplotlib --exclude-module PIL --exclude-module pytest `
    (Join-Path $codigo 'Noctis.pyw')
if ($LASTEXITCODE -ne 0) { throw 'Falha ao gerar o .exe' }

# o Windows deixa renomear um .exe em uso: a versão aberta continua rodando até ser fechada
$anterior = Join-Path $raiz 'Noctis.anterior.exe'
Remove-Item $anterior -Force -ErrorAction SilentlyContinue
Get-ChildItem $raiz -Filter 'Noctis.anterior-*.exe' | Remove-Item -Force -ErrorAction SilentlyContinue
# o anterior ainda aberto não pode ser apagado: guarda o atual com outro nome
$nome = if (Test-Path $anterior) { "Noctis.anterior-$(Get-Date -Format 'yyyyMMdd-HHmmss').exe" } else { 'Noctis.anterior.exe' }
if (Test-Path $exe) { Rename-Item $exe $nome }
Copy-Item (Join-Path $saida 'Noctis.exe') $exe -Force
Write-Host "Pronto: $exe"
