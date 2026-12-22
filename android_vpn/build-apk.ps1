param(
    [string]$Sdk = (Join-Path $PSScriptRoot '.toolchain'),
    [string]$Jdk = $env:JAVA_HOME,
    [string]$KeyStore = (Join-Path $PSScriptRoot '.signing\preview.p12'),
    [ValidatePattern('^\d+\.\d+\.\d+$')][string]$VersionName = '0.4.1',
    [ValidateRange(1, 2100000000)][int]$VersionCode = 8,
    [string]$OutputDirectory = (Join-Path $PSScriptRoot 'build')
)
$ErrorActionPreference = 'Stop'
if (-not $Jdk) { throw 'Set JAVA_HOME or pass -Jdk with a JDK 17+ path.' }
if (-not (Test-Path -LiteralPath $KeyStore) -or -not $env:GUILDVPN_KEYSTORE_PASSWORD) {
    throw 'Set GUILDVPN_KEYSTORE_PASSWORD and pass the existing signing key with -KeyStore.'
}
$key = (Resolve-Path -LiteralPath $KeyStore).Path
$env:JAVA_HOME = $Jdk
$platform = Join-Path $Sdk 'platforms\android-35\android.jar'
$tools = Join-Path $Sdk 'build-tools\35.0.0'
$src = Join-Path $PSScriptRoot 'app\src\main'
$build = [IO.Path]::GetFullPath($OutputDirectory)
$classes = Join-Path $build ([Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $build,$classes | Out-Null
function Invoke-BuildTool($Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Build tool failed: $Executable ($LASTEXITCODE)" }
}
$sources = @(Get-ChildItem (Join-Path $src 'java') -Recurse -Filter '*.java' | ForEach-Object FullName)
Invoke-BuildTool (Join-Path $Jdk 'bin\javac.exe') (@('--release','8','-encoding','UTF-8','-classpath',$platform,'-d',$classes) + $sources)
$classFiles = @(Get-ChildItem $classes -Recurse -Filter '*.class' | ForEach-Object FullName)
Invoke-BuildTool (Join-Path $Jdk 'bin\java.exe') (@('-cp',(Join-Path $tools 'lib\d8.jar'),'com.android.tools.r8.D8','--min-api','26','--lib',$platform,'--output',$classes) + $classFiles)
$resources = Join-Path $classes 'resources.zip'
$unsigned = Join-Path $classes 'unsigned.apk'
Push-Location $PSScriptRoot
try {
    $relativeResources = [IO.Path]::GetRelativePath($PSScriptRoot,$resources)
    $relativeUnsigned = [IO.Path]::GetRelativePath($PSScriptRoot,$unsigned)
    $relativePlatform = [IO.Path]::GetRelativePath($PSScriptRoot,$platform)
    Invoke-BuildTool (Join-Path $tools 'aapt2.exe') @('compile','--dir','app\src\main\res','-o',$relativeResources)
    Invoke-BuildTool (Join-Path $tools 'aapt2.exe') @('link','-I',$relativePlatform,'--manifest','app\src\main\AndroidManifest.xml','--version-code',"$VersionCode",'--version-name',$VersionName,'-o',$relativeUnsigned,$relativeResources)
    $archive = [IO.Compression.ZipFile]::Open($unsigned,[IO.Compression.ZipArchiveMode]::Update)
    try { [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,(Join-Path $classes 'classes.dex'),'classes.dex') | Out-Null }
    finally { $archive.Dispose() }
    $aligned = Join-Path $classes 'aligned.apk'
    Invoke-BuildTool (Join-Path $tools 'zipalign.exe') @('-f','-p','4',$relativeUnsigned,[IO.Path]::GetRelativePath($PSScriptRoot,$aligned))
} finally { Pop-Location }
$apk = Join-Path $build "Guild-VPN-Control-$VersionName.apk"
Invoke-BuildTool (Join-Path $Jdk 'bin\java.exe') @('-jar',(Join-Path $tools 'lib\apksigner.jar'),'sign','--ks',$key,'--ks-pass','env:GUILDVPN_KEYSTORE_PASSWORD','--ks-key-alias','guildvpn-preview','--out',$apk,$aligned)
Invoke-BuildTool (Join-Path $Jdk 'bin\java.exe') @('-jar',(Join-Path $tools 'lib\apksigner.jar'),'verify','--verbose','--print-certs',$apk)
Get-Item -LiteralPath $apk | Select-Object FullName,Length
