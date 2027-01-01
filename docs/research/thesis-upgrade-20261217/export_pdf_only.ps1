$ErrorActionPreference='Stop'
$dir='D:\green-agent\output\thesis-upgrade-20261217'
$file=Join-Path $dir '论文修订稿.docx'
$pdf=Join-Path $dir '论文修订稿.pdf'
$app=$null
$doc=$null
function Step($msg){ Write-Output ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg) }
try{
    Step "Launching Word COM (ReadOnly export via wdExportFromTo=3)"
    $app=New-Object -ComObject Word.Application
    $app.Visible=$false
    $app.DisplayAlerts=0
    $app.AutomationSecurity=3
    $doc=$app.Documents.Open($file,$false,$true,$false)
    $total=$doc.ComputeStatistics(2)
    Step ("Opened DOCX, total pages=" + $total)
    $sw=[System.Diagnostics.Stopwatch]::StartNew()
    $doc.ExportAsFixedFormat($pdf,17,$false,0,3,1,$total,0,$false,$false,0,$false,$true,$false)
    Step ("Exported full PDF in " + $sw.ElapsedMilliseconds + "ms")
    [pscustomobject]@{
        pages=$total
        equations=$doc.OMaths.Count
        tables=$doc.Tables.Count
        images=$doc.InlineShapes.Count
        toc=$doc.TablesOfContents.Count
        pdf_bytes=(Get-Item $pdf).Length
        word=$app.Version
    }|ConvertTo-Json
} finally {
    if ($null -ne $doc){$doc.Close(0)}
    if ($null -ne $app){$app.Quit()}
}
