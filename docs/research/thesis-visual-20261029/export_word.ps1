$ErrorActionPreference='Stop'
$taskBase='D:\green-agent\docs\research\thesis-visual-20261029\candidate'
$taskDocPath=Join-Path $taskBase '论文初稿_开题框架修订版.docx'
$taskPdfPath=Join-Path $taskBase '论文初稿_开题框架修订版.pdf'
$taskWord=$null
$taskDoc=$null
try {
 $taskWord=New-Object -ComObject Word.Application
 $taskWord.Visible=$false
 $taskWord.DisplayAlerts=0
 $taskWord.AutomationSecurity=3
 $taskDoc=$taskWord.Documents.Open($taskDocPath,$false,$false,$false)
 $taskDoc.Fields.Update() | Out-Null
 foreach($taskToc in $taskDoc.TablesOfContents){
  $taskToc.Update()
  $taskToc.Range.Font.Size=10.5
  $taskToc.Range.ParagraphFormat.LineSpacingRule=4
  $taskToc.Range.ParagraphFormat.LineSpacing=16
  $taskToc.Range.ParagraphFormat.SpaceBefore=0
  $taskToc.Range.ParagraphFormat.SpaceAfter=0
 }
 $taskDoc.Repaginate()
 foreach($taskToc in $taskDoc.TablesOfContents){$taskToc.UpdatePageNumbers()}
 $taskDoc.Save()
 $taskDoc.ExportAsFixedFormat($taskPdfPath,17)
 $taskHeadingPages=@()
 foreach($taskP in $taskDoc.Paragraphs){
  $taskT=$taskP.Range.Text.Trim()
  if($taskT -match '^第[1-6]章' -and $taskP.OutlineLevel -eq 1){$taskHeadingPages += [pscustomobject]@{title=$taskT;absolute_page=$taskP.Range.Information(3);printed_page=$taskP.Range.Information(1)}}
 }
 $taskResult=[pscustomobject]@{pages=$taskDoc.ComputeStatistics(2);equations=$taskDoc.OMaths.Count;tables=$taskDoc.Tables.Count;figures=$taskDoc.InlineShapes.Count;toc=$taskDoc.TablesOfContents.Count;word_version=$taskWord.Version;headings=$taskHeadingPages;pdf=$taskPdfPath}
 $taskResult | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath 'D:\green-agent\docs\research\thesis-visual-20261029\word-export.json' -Encoding utf8
 $taskResult | ConvertTo-Json -Depth 5
} finally {
 if($null -ne $taskDoc){$taskDoc.Close(0)}
 if($null -ne $taskWord){$taskWord.Quit()}
}
