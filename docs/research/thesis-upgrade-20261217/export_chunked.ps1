$ErrorActionPreference='Stop'
$dir='D:\green-agent\output\thesis-upgrade-20261217'
$file=Join-Path $dir '论文修订稿.docx'
$chunksDir='D:\green-agent\.dev-run\thesis-upgrade-20261217\pdf_chunks'
New-Item -ItemType Directory -Force -Path $chunksDir | Out-Null
Get-ChildItem $chunksDir -Filter '*.pdf' -ErrorAction SilentlyContinue | Remove-Item -Force
$app=$null
$doc=$null
function Step($msg){ Write-Output ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg) }
try{
    Step "Launching Word COM"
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
    $total=$doc.ComputeStatistics(2)
    Step ("Saved DOCX, total pages=" + $total)
    $stepSize=20
    $idx=0
    for($start=1; $start -le $total; $start+=$stepSize){
        $end=[Math]::Min($start + $stepSize - 1, $total)
        $out=Join-Path $chunksDir ("chunk_{0:D2}_{1}_{2}.pdf" -f $idx, $start, $end)
        $sw=[System.Diagnostics.Stopwatch]::StartNew()
        $doc.ExportAsFixedFormat($out,17,$false,0,3,$start,$end,0,$false,$false,0,$false,$true,$false)
        Step ("Exported pages $start-$end in " + $sw.ElapsedMilliseconds + "ms")
        $idx++
    }
    Step "All chunks exported"
} finally {
    if ($null -ne $doc){$doc.Close(0)}
    if ($null -ne $app){$app.Quit()}
}
