$ErrorActionPreference='Stop'
$dir='D:\green-agent\output\thesis-upgrade-20261217'
$file=Join-Path $dir '论文修订稿.docx'
$pdf=Join-Path $dir '论文修订稿.pdf'
$app=$null
$doc=$null
function Step($msg){ Write-Output ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg) }
try{
    Step "Launching Word COM (Pass 1: TOC + NUMPAGES)"
    $app=New-Object -ComObject Word.Application
    $app.Visible=$false
    $app.DisplayAlerts=0
    $app.AutomationSecurity=3
    $doc=$app.Documents.Open($file,$false,$false,$false)
    $tab=$doc.TablesOfContents.Item(1)
    $tab.Update()
    $tab.Range.Font.Size=10.5
    $tab.Range.ParagraphFormat.LineSpacingRule=4
    $tab.Range.ParagraphFormat.LineSpacing=16
    $tab.Range.ParagraphFormat.SpaceBefore=0
    $tab.Range.ParagraphFormat.SpaceAfter=0
    foreach($f in $doc.Fields){if($f.Type -eq 26){$f.Update()|Out-Null}}
    $tab.UpdatePageNumbers()
    $doc.Save()
    $doc.Close(0)
    $doc=$null
    Step "Pass 1 saved & closed cleanly. Reopening read-only for PDF export..."
    $doc=$app.Documents.Open($file,$false,$true,$false)
    $sw=[System.Diagnostics.Stopwatch]::StartNew()
    $doc.ExportAsFixedFormat($pdf,17,$false,0,0,1,1,0,$false,$false,0,$false,$true,$false)
    Step ("Exported full PDF in " + $sw.ElapsedMilliseconds + "ms")
    [pscustomobject]@{
        pages=$doc.ComputeStatistics(2)
        equations=$doc.OMaths.Count
        tables=$doc.Tables.Count
        images=$doc.InlineShapes.Count
        toc=$doc.TablesOfContents.Count
        word=$app.Version
    }|ConvertTo-Json
} finally {
    if ($null -ne $doc){$doc.Close(0)}
    if ($null -ne $app){$app.Quit()}
}
