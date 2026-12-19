# Windows 기본 OCR(한국어) 서버. bot/ocr.py 가 실행해서 계속 붙잡고 씀.
# 표준입력으로 PNG 경로 한 줄 → 줄마다 "x<TAB>y<TAB>w<TAB>h<TAB>글자" 출력 → "##END##"
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Console]::InputEncoding = [Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
    $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op))
    $task.Wait() | Out-Null
    $task.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('ko'))
if ($null -eq $engine) { "ERR`tno-korean-ocr"; "##END##"; exit 1 }
"READY"

while ($true) {
    $path = [Console]::In.ReadLine()
    if ($null -eq $path -or $path -eq 'exit') { break }
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        foreach ($line in $result.Lines) {
            $x1 = 1e9; $y1 = 1e9; $x2 = 0; $y2 = 0
            foreach ($w in $line.Words) {
                $r = $w.BoundingRect
                if ($r.X -lt $x1) { $x1 = $r.X }
                if ($r.Y -lt $y1) { $y1 = $r.Y }
                if ($r.X + $r.Width -gt $x2) { $x2 = $r.X + $r.Width }
                if ($r.Y + $r.Height -gt $y2) { $y2 = $r.Y + $r.Height }
            }
            "{0}`t{1}`t{2}`t{3}`t{4}" -f [int]$x1, [int]$y1, [int]($x2 - $x1), [int]($y2 - $y1), $line.Text
        }
        $bitmap.Dispose()
        $stream.Dispose()
    } catch {
        $e = $_.Exception
        while ($e.InnerException) { $e = $e.InnerException }
        "ERR`t$($e.GetType().Name): $($e.Message)"
        if ($stream) { try { $stream.Dispose() } catch {} }
    }
    "##END##"
}
