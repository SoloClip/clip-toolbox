# 原生 Windows ARM64 CPU whisper.cpp；不要求終端使用者安裝編譯器。
param([Parameter(Mandatory=$true)][string]$Stage)
$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ARCH -ne 'ARM64') { throw 'Expected Windows ARM64 runner.' }
New-Item -ItemType Directory -Path $Stage -Force | Out-Null
$Stage = (Resolve-Path $Stage).Path
$temp = Join-Path $env:RUNNER_TEMP ("whisper-src-" + [Guid]::NewGuid().ToString("N"))
$src = Join-Path $temp 'src'
$build = Join-Path $temp 'build'

function Invoke-Checked([string]$Command, [string[]]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command failed: $LASTEXITCODE" }
}
function Get-Fixture([string]$Url, [string]$Path, [string]$Algorithm, [string]$Hash) {
    Invoke-Checked curl.exe @('--fail','--location','--retry','3','--connect-timeout','20','--max-time','600',$Url,'-o',$Path)
    if ((Get-FileHash -Algorithm $Algorithm -LiteralPath $Path).Hash -ne $Hash) { throw "Fixture hash mismatch: $Path" }
}

try {
    New-Item -ItemType Directory -Path $temp | Out-Null
    Invoke-Checked git @('clone','--depth','1','--branch','v1.9.6','https://github.com/ggml-org/whisper.cpp.git',$src)
    $commit = (& git -C $src rev-parse HEAD).Trim()
    # v1.9.6 annotated release tag points to this exact commit, not the version-bump commit.
    $expectedCommit = '96ec4d9823e9d0211944172da35f9f29134af990'
    if ($LASTEXITCODE -ne 0 -or $commit -ne $expectedCommit) {
        throw "Unexpected Whisper source revision: expected $expectedCommit; got $commit"
    }
    Write-Host "Verified Whisper.cpp v1.9.6 commit: $commit"

    Invoke-Checked cmake @('-S',$src,'-B',$build,'-G','Visual Studio 18 2026','-A','ARM64','-DCMAKE_BUILD_TYPE=Release',
        '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded','-DBUILD_SHARED_LIBS=OFF',
        '-DGGML_BACKEND_DL=OFF','-DGGML_NATIVE=OFF','-DGGML_OPENMP=OFF','-DGGML_BLAS=OFF',
        '-DGGML_CCACHE=OFF','-DGGML_METAL=OFF','-DWHISPER_COREML=OFF',
        '-DWHISPER_BUILD_TESTS=OFF','-DWHISPER_BUILD_EXAMPLES=ON','-DWHISPER_BUILD_SERVER=OFF')
    Invoke-Checked cmake @('--build',$build,'--config','Release','--target','whisper-cli','--parallel','3')
    $cli = Join-Path $build 'bin/Release/whisper-cli.exe'
    if (-not (Test-Path -LiteralPath $cli)) { throw 'Missing built whisper-cli.exe' }
    $destination = Join-Path $Stage 'whisper-cli.exe'
    Copy-Item -LiteralPath $cli -Destination $destination -Force
    python -c "import sys,struct; f=open(sys.argv[1],'rb'); f.seek(60); off=struct.unpack('<I',f.read(4))[0]; f.seek(off); assert f.read(4)==b'PE\x00\x00' and struct.unpack('<H',f.read(2))[0]==0xaa64" $destination
    if ($LASTEXITCODE -ne 0) { throw 'Whisper executable is not native ARM64.' }
    $help = (& $destination --help 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { throw 'Whisper help failed.' }
    foreach ($flag in @('--no-gpu','--output-json-full','--vad-model','--no-fallback','--no-speech-thold','--logprob-thold','--split-on-word','--suppress-nst')) {
        if (-not $help.Contains($flag)) { throw "Missing CLI flag: $flag" }
    }
    $licenses = Join-Path $Stage 'licenses'
    New-Item -ItemType Directory -Path $licenses -Force | Out-Null
    Copy-Item (Join-Path $src 'LICENSE') (Join-Path $licenses 'LICENSE-whisper.cpp.txt')
    if (Test-Path (Join-Path $src 'ggml/LICENSE')) { Copy-Item (Join-Path $src 'ggml/LICENSE') (Join-Path $licenses 'LICENSE-ggml.txt') }
    if (Test-Path (Join-Path $src 'licenses')) { Copy-Item (Join-Path $src 'licenses') (Join-Path $licenses 'upstream') -Recurse }
    @('whisper.cpp v1.9.6','Source: https://github.com/ggml-org/whisper.cpp',"Commit: $commit",'Windows ARM64 CPU build (MIT)') |
        Set-Content (Join-Path $licenses 'BUILD-NOTICE.txt') -Encoding utf8
    $fixtures = Join-Path $Stage 'fixtures'
    New-Item -ItemType Directory -Path $fixtures -Force | Out-Null
    Copy-Item (Join-Path $src 'samples/jfk.wav') (Join-Path $fixtures 'audio.wav')
    Get-Fixture 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.bin' (Join-Path $fixtures 'ggml-tiny.bin') 'SHA1' 'bd577a113a864445d4c299885e0cb97d4ba92b5f'
    Get-Fixture 'https://huggingface.co/ggml-org/silero-v5.1.2/resolve/60cbe3094451f5bb86ecd0307c814356da24cdf6/ggml-silero-v5.1.2.bin' (Join-Path $fixtures 'ggml-silero-v5.1.2.bin') 'SHA256' '29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf'
} finally {
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
}
