param([string]$Mode,[string]$Path,[string]$Phrase,[int]$Rate)
$ErrorActionPreference="Stop"
Add-Type -AssemblyName System.Speech
if ($Mode -eq "speak") {
    $s=[System.Speech.Synthesis.SpeechSynthesizer]::new()
    try {
        $s.SelectVoice("Microsoft David Desktop")
        $s.Rate=$Rate
        $s.SetOutputToWaveFile($Path)
        $s.Speak($Phrase)
    } finally { $s.Dispose() }
} else {
    $r=[System.Speech.Recognition.SpeechRecognitionEngine]::new([cultureinfo]"en-US")
    try {
        $choices=[System.Speech.Recognition.Choices]::new([string[]]@("red apple","green forest","blue ocean","yellow flower","purple mountain","orange juice","silver moon","golden sun","white snow","black coffee"))
        $builder=[System.Speech.Recognition.GrammarBuilder]::new($choices)
        $builder.Culture=$r.RecognizerInfo.Culture
        $r.LoadGrammar([System.Speech.Recognition.Grammar]::new($builder))
        $r.SetInputToWaveFile($Path)
        $result=$r.Recognize()
        if (!$result) { throw "No recognition" }
        $result.Text
    } finally { $r.Dispose() }
}
