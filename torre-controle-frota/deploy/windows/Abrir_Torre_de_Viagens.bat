@echo off
chcp 65001 >nul
rem ===== Torre de Viagens - abre o painel de viagens (prazo, jornada e alertas) em qualquer rede da empresa =====
rem Mesmo padrao do atalho do Painel Geral: procura sozinho o servidor da Torre (nao depende de DNS nem de IP fixo).
rem Para abrir em tela cheia (TV): crie um atalho deste arquivo e acrescente  tv  no fim do destino.
rem NAO FOI TESTADO NO WINDOWS (preparado a partir do atalho do Painel Geral, que ja funciona). Teste com:  Abrir_Torre_de_Viagens.bat teste
set "TORRE_BAT=%~f0"
set "TORRE_ARG=%~1"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:TORRE_BAT, [Text.Encoding]::UTF8); $i = $t.LastIndexOf('#INICIO' + '_PS#'); iex $t.Substring($i)"
exit /b

#INICIO_PS#
$ErrorActionPreference = 'SilentlyContinue'
$Host.UI.RawUI.WindowTitle = 'Torre de Viagens - procurando o servidor...'
Write-Host ''
Write-Host '  Torre de Viagens - Transbahia' -ForegroundColor Green
Write-Host '  Procurando o servidor da Torre na rede da empresa...'
$porta = 8792
$memoria = Join-Path $env:LOCALAPPDATA 'TorreViagens_ultimo_ip.txt'

function Testar-Torre([string]$ip, [int]$ms) {
  try {
    $req = [Net.WebRequest]::Create("http://${ip}:$porta/torre-ping"); $req.Timeout = $ms; $req.Proxy = $null
    $resp = $req.GetResponse(); $txt = (New-Object IO.StreamReader($resp.GetResponseStream())).ReadToEnd(); $resp.Close()
    return (($txt -match '"torre"\s*:\s*"transbahia"') -and ($txt -match '"modulo"\s*:\s*"viagens"'))
  } catch { return $false }
}

# 1) candidato rapido: ultimo IP que funcionou neste PC
$cand = New-Object Collections.ArrayList
if (Test-Path $memoria) { [void]$cand.Add((Get-Content $memoria -TotalCount 1).Trim()) }
$achado = $null
if ($env:TORRE_ARG -eq 'teste-varredura') { $cand.Clear(); $env:TORRE_ARG = 'teste' }
foreach ($c in ($cand | Where-Object { $_ } | Select-Object -Unique)) { if (Testar-Torre $c 2500) { $achado = $c; break } }

# 2) se nao achou, varre as faixas da empresa (so a porta da Torre; resposta conferida pela assinatura)
if (-not $achado) {
  Write-Host '  Varrendo a rede (leva alguns segundos)...'
  $faixas = @('10.2.3', '10.2.2', '10.2.1', '10.2.0', '10.2.4', '10.2.5')
  foreach ($meu in (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -match '^10\.2\.' }).IPAddress) {
    $f = ($meu -split '\.')[0..2] -join '.'; if ($faixas -notcontains $f) { $faixas = @($f) + $faixas }
  }
  foreach ($f in $faixas) {
    $tent = foreach ($n in 1..254) { $cl = New-Object Net.Sockets.TcpClient; [pscustomobject]@{ ip = "$f.$n"; cl = $cl; t = $cl.ConnectAsync("$f.$n", $porta) } }
    Start-Sleep -Milliseconds 1500
    $abertos = @($tent | Where-Object { $_.t.Status -eq 'RanToCompletion' } | ForEach-Object { $_.ip })
    $tent | ForEach-Object { $_.cl.Dispose() }
    foreach ($ip in $abertos) { if (Testar-Torre $ip 3000) { $achado = $ip; break } }
    if ($achado) { break }
  }
}

if ($achado) {
  Set-Content -Path $memoria -Value $achado
  $url = "http://${achado}:$porta/"
  Write-Host "  Torre encontrada: $url" -ForegroundColor Green
  if ($env:TORRE_ARG -eq 'teste') { return }
  if ($env:TORRE_ARG -eq 'tv') {
    $url = $url + '?tv=1'
    $chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe", "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($chrome) { Start-Process $chrome -ArgumentList '--kiosk', $url } else { Start-Process $url }
  } else { Start-Process $url }
  Start-Sleep -Seconds 2
} else {
  Write-Host ''
  Write-Host '  Nao encontrei a Torre de Viagens na rede.' -ForegroundColor Red
  Write-Host '  O servidor pode estar desligado ou fora da rede. Avise o responsavel pela TI.'
  Write-Host '  Pressione Enter para fechar.'
  if ($env:TORRE_ARG -ne 'teste') { [void](Read-Host) }
}
