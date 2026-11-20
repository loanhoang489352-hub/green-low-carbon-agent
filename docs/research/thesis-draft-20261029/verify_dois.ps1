$ErrorActionPreference='Continue'
$taskRoot=Split-Path -Parent $MyInvocation.MyCommand.Path
$taskDois=@(
@('white2019','10.1177/0022242919825649'),
@('prochaska1997','10.4278/0890-1171-12.1.38'),
@('ajzen1991','10.1016/0749-5978(91)90020-T'),
@('petty1986','10.1016/S0065-2601(08)60214-2'),
@('robertson2009','10.1561/1500000019'),
@('karpukhin2020','10.18653/v1/2020.emnlp-main.550'),
@('reimers2019','10.18653/v1/D19-1410'),
@('es2024','10.18653/v1/2024.eacl-demo.16'),
@('salemi2024','10.18653/v1/2024.acl-long.399'),
@('gao2023','10.18653/v1/2023.emnlp-main.398'),
@('peffers2007','10.2753/MIS0742-1222240302'),
@('wang2022','10.2147/PRBM.S373123'),
@('park2023','10.1145/3586183.3606763'),
@('liu2024','10.1162/tacl_a_00638'),
@('ipcc2023','10.59327/IPCC/AR6-9789291691647')
)
$taskRows=foreach($taskPair in $taskDois){
 try{
  $taskUri='https://api.crossref.org/works/'+[uri]::EscapeDataString($taskPair[1])
  $taskRecord=Invoke-RestMethod -Uri $taskUri -Headers @{'User-Agent'='GreenAgentThesisBibliography/1.0'} -TimeoutSec 25
  [pscustomobject]@{key=$taskPair[0];doi=$taskPair[1];status='metadata_verified';message=$taskRecord.message;checked_date='2026-10-29'}
 }catch{
  [pscustomobject]@{key=$taskPair[0];doi=$taskPair[1];status='lookup_failed';error=$_.Exception.Message;checked_date='2026-10-29'}
 }
}
$taskRows | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath (Join-Path $taskRoot 'crossref-verified.json') -Encoding utf8
$taskRows | ForEach-Object { Write-Output ($_.key+' '+$_.status+' '+($_.message.title -join ' ')) }
