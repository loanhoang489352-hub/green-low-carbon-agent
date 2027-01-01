param([Parameter(Mandatory=$true)][ValidatePattern('^[0-9]{2,3}$')][string]$Build,[switch]$Chunk,[switch]$Reuse)
$ErrorActionPreference='Stop'
$work=[System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../../.dev-run/thesis-recheck-20261227'))
$master=Join-Path $work ("master"+$Build+".docx")
$file=Join-Path $work ("word"+$Build+".docx")
$pdf=Join-Path $work ("word"+$Build+".pdf")
if (-not $Reuse) { Copy-Item -LiteralPath $master -Destination $file }
$word=$null
$doc=$null
try {
    $word=New-Object -ComObject Word.Application
    $word.Visible=$false
    $word.DisplayAlerts=0
    $word.AutomationSecurity=3
    $doc=$word.Documents.Open($file,$false,$false,$false)
    $doc.TrackRevisions=$false
    $doc.RemovePersonalInformation=$true
    $doc.Repaginate()
    $indexCount=$doc.TablesOfContents.Count
    $figureCount=$doc.TablesOfFigures.Count
    Write-Output "Open $Build pages=$($doc.ComputeStatistics(2)), indices=$indexCount lists=$figureCount"
    if (-not $Reuse) {
        for ($i=1; $i -le $indexCount; $i++) { $doc.TablesOfContents.Item($i).Update() }
        for ($i=1; $i -le $figureCount; $i++) { $doc.TablesOfFigures.Item($i).Update() }
        if (($indexCount+$figureCount) -lt 3) {
            foreach ($f in $doc.Fields) { if ($f.Type -eq 13) { $null=$f.Update() } }
        }
    }
    foreach ($pass in 1..2) {
        $doc.Repaginate()
        for ($i=1; $i -le $indexCount; $i++) { $doc.TablesOfContents.Item($i).UpdatePageNumbers() }
        for ($i=1; $i -le $figureCount; $i++) { $doc.TablesOfFigures.Item($i).UpdatePageNumbers() }
    }
    $doc.Repaginate()
    $doc.Save()
    $total=$doc.ComputeStatistics(2)
    Write-Output "Saved pages=$total, math=$($doc.OMaths.Count), tables=$($doc.Tables.Count), figures=$($doc.InlineShapes.Count)"
    if ($Chunk) {
        for ($a=1; $a -le $total; $a+=20) {
            $end=[Math]::Min($a+19,$total)
            $out=Join-Path $work ("word"+$Build+"-"+$a+".pdf")
            $doc.ExportAsFixedFormat($out,17,$false,0,3,$a,$end,0,$false,$false,0,$false,$true,$false)
            Write-Output "Exported $a to $end"
        }
    } else {
        $doc.ExportAsFixedFormat($pdf,17,$false,0,0,1,1,0,$false,$false,1,$true,$true,$false)
        Write-Output "Exported PDF $((Get-Item -LiteralPath $pdf).Length) bytes"
    }
} finally {
    if ($doc) { $doc.Close(0); $null=[System.Runtime.InteropServices.Marshal]::ReleaseComObject($doc) }
    if ($word) { $word.Quit(); $null=[System.Runtime.InteropServices.Marshal]::ReleaseComObject($word) }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}

