param(
    [Parameter(Mandatory = $true)][string]$Text,
    [Parameter(Mandatory = $true)][string]$OutFile,
    [string]$Voice = "Microsoft Heami"
)

# Windows SAPI로 한국어 문장을 WAV 파일로 만든다. 재생은 호출하는 쪽이 한다.
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SelectVoice($Voice)
$synth.SetOutputToWaveFile($OutFile)
$synth.Speak($Text)
$synth.Dispose()
