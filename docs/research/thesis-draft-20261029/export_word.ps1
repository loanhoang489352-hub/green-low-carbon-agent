$ErrorActionPreference='Stop'
$taskBase='D:\green-agent\output\thesis-20261029'
$taskDocPath=Join-Path $taskBase '论文初稿.docx'
$taskPdfPath=Join-Path $taskBase '论文初稿.pdf'
$taskWord=$null
$taskDoc=$null
try {
 $taskWord=New-Object -ComObject Word.Application
 $taskWord.Visible=$false
 $taskWord.DisplayAlerts=0
 $taskWord.AutomationSecurity=3
 $taskDoc=$taskWord.Documents.Open($taskDocPath,$false,$false,$false)
 $taskMathErrors=0
 # Equations are already native, structured OMML. Re-parsing UnicodeMath
 # would corrupt literal @ in Hit@k and MRR@k.
 $taskDoc.Fields.Update() | Out-Null
 foreach($taskToc in $taskDoc.TablesOfContents){$taskToc.Update()}
 foreach($taskToc in $taskDoc.TablesOfContents){
  $taskToc.Range.Font.Size=10.5
  $taskToc.Range.ParagraphFormat.LineSpacingRule=4
  $taskToc.Range.ParagraphFormat.LineSpacing=15
  $taskToc.Range.ParagraphFormat.SpaceBefore=0
  $taskToc.Range.ParagraphFormat.SpaceAfter=0
 }
 $taskDoc.Repaginate()
 foreach($taskToc in $taskDoc.TablesOfContents){$taskToc.UpdatePageNumbers()}
 $taskDoc.Save()
 $taskDoc.ExportAsFixedFormat($taskPdfPath,17)
 $taskResult=[pscustomobject]@{pages=$taskDoc.ComputeStatistics(2);equations=$taskDoc.OMaths.Count;math_build_errors=$taskMathErrors;toc=$taskDoc.TablesOfContents.Count;word_version=$taskWord.Version;renderer='Microsoft Word separate hidden instance';pdf=$taskPdfPath}
 $taskResult | ConvertTo-Json | Set-Content -LiteralPath 'D:\green-agent\docs\research\thesis-draft-20261029\word-export.json' -Encoding utf8
 $taskResult | ConvertTo-Json
} finally {
 if($null -ne $taskDoc){$taskDoc.Close(0)}
 if($null -ne $taskWord){$taskWord.Quit()}
}
