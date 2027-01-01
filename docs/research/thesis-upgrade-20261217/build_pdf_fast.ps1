$ErrorActionPreference='Stop'
$file='D:\green-agent\output\thesis-upgrade-20261217\论文修订稿.docx'
$chunksDir='D:\green-agent\.dev-run\thesis-upgrade-20261217\pdf_slices'
New-Item -ItemType Directory -Force -Path $chunksDir | Out-Null
Get-ChildItem $chunksDir -Filter '*.pdf' -ErrorAction SilentlyContinue | Remove-Item -Force
$app=$null
$doc=$null
try{
    $app=New-Object -ComObject Word.Application
    $app.Visible=$false
    $app.DisplayAlerts=0
    $doc=$app.Documents.Open($file,$false,$true,$false)
    $ranges=@(@(1,5),@(6,8),@(9,15),@(16,20),@(21,50),@(51,89),@(90,105),@(106,125))
    $idx=0
    foreach($r in $ranges){
        $a=$r[0]; $b=$r[1]
        $out=Join-Path $chunksDir ("s_{0:D2}_{1}_{2}.pdf" -f $idx, $a, $b)
        $sw=[System.Diagnostics.Stopwatch]::StartNew()
        $doc.ExportAsFixedFormat($out,17,$false,0,3,$a,$b,0,$false,$false,0,$false,$true,$false)
        Write-Output ("OK $a-$b in " + $sw.ElapsedMilliseconds + "ms")
        $idx++
    }
    Write-Output "ALL_SLICES_OK"
} finally {
    if ($null -ne $doc){$doc.Close(0)}
    if ($null -ne $app){$app.Quit()}
}
