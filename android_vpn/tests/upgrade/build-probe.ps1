param([string]$Jdk = $env:JAVA_HOME, [string]$KeyStore, [string]$Sdk)
$ErrorActionPreference = 'Stop'
if (-not $Jdk) { throw 'Set JAVA_HOME or pass -Jdk with a JDK 17+ path.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Sdk) { $Sdk = Join-Path $root '.toolchain' }
$sdk = (Resolve-Path -LiteralPath $Sdk).Path
$tools = Join-Path $sdk 'build-tools\35.0.0'
$platform = Join-Path $sdk 'platforms\android-35\android.jar'
$out = Join-Path $root 'build\upgrade-probe'
$signer = Join-Path $tools 'lib\apksigner.jar'
if (-not $KeyStore) { $KeyStore = Join-Path $root '.signing\preview.p12' }
if (-not (Test-Path -LiteralPath $KeyStore) -or -not $env:GUILDVPN_KEYSTORE_PASSWORD) {
    throw 'The emulator probe requires a local signing key and GUILDVPN_KEYSTORE_PASSWORD.'
}
$key = (Resolve-Path -LiteralPath $KeyStore).Path
New-Item -ItemType Directory -Force $out | Out-Null
function Invoke-Tool($Path, [string[]]$Arguments) {
    & $Path @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Probe build failed: $Path ($LASTEXITCODE)" }
}
$java = Join-Path $Jdk 'bin\java.exe'
Invoke-Tool (Join-Path $Jdk 'bin\javac.exe') @('--release','8','-encoding','UTF-8','-classpath',$platform,'-d',$out,(Join-Path $PSScriptRoot 'UpgradeCheck.java'))
Invoke-Tool $java @('-cp',(Join-Path $tools 'lib\d8.jar'),'com.android.tools.r8.D8','--min-api','26','--lib',$platform,'--output',$out,(Join-Path $out 'ru\guildmanager\vpnadmin\upgradecheck\UpgradeCheck.class'))
Push-Location $root
try {
    $relativePlatform = [IO.Path]::GetRelativePath($root, $platform)
    Invoke-Tool (Join-Path $tools 'aapt2.exe') @('link','-I',$relativePlatform,'--manifest','tests\upgrade\AndroidManifest.xml','-o','build\upgrade-probe\unsigned.apk')
    $archive = [IO.Compression.ZipFile]::Open((Join-Path $out 'unsigned.apk'), [IO.Compression.ZipArchiveMode]::Update)
    try { [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,(Join-Path $out 'classes.dex'),'classes.dex') | Out-Null }
    finally { $archive.Dispose() }
    Invoke-Tool (Join-Path $tools 'zipalign.exe') @('-f','-p','4','build\upgrade-probe\unsigned.apk','build\upgrade-probe\aligned.apk')
} finally { Pop-Location }
Invoke-Tool $java @('-jar',$signer,'sign','--ks',$key,'--ks-pass','env:GUILDVPN_KEYSTORE_PASSWORD','--ks-key-alias','guildvpn-preview','--out',(Join-Path $out 'probe.apk'),(Join-Path $out 'aligned.apk'))
