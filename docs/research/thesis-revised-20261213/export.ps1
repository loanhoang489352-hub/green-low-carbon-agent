$ErrorActionPreference='Stop'
$dir='D:\green-agent\output\thesis-revised-20261213'
$file=Join-Path $dir '论文修订稿.docx'
$pdf=Join-Path $dir '论文修订稿.pdf'
$app=$null
$doc=$null
try{
$app=New-Object -ComObject Word.Application
$app.Visible=$false
$app.DisplayAlerts=0
$app.AutomationSecurity=3
$doc=$app.Documents.Open($file,$false,$false,$false)
$doc.Fields.Update()|Out-Null
$tab=$doc.TablesOfContents.Item(1)
$tab.Update()
$tab.Range.Font.Size=10.5
$tab.Range.ParagraphFormat.LineSpacingRule=4
$tab.Range.ParagraphFormat.LineSpacing=16
$tab.Range.ParagraphFormat.SpaceBefore=0
$tab.Range.ParagraphFormat.SpaceAfter=0
$doc.Repaginate()
$tab.UpdatePageNumbers()
foreach($f in $doc.Fields){if($f.Type -eq 26){$f.Update()|Out-Null}}
$doc.Repaginate()
$tab.UpdatePageNumbers()
$doc.Save()
$doc.ExportAsFixedFormat($pdf,17)
[pscustomobject]@{pages=$doc.ComputeStatistics(2);equations=$doc.OMaths.Count;tables=$doc.Tables.Count;images=$doc.InlineShapes.Count;toc=$doc.TablesOfContents.Count;word=$app.Version}|ConvertTo-Json
} finally {
if ($null -ne $doc){$doc.Close(0)}
if ($null -ne $app){$app.Quit()}
}
