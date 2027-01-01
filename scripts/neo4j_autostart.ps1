param(
    [string]$Neo4jHome = 'D:\Neo4j\neo4j-community-5.15.0',
    [int]$Port = 7474
)

$ErrorActionPreference = 'Stop'
$launcher = Join-Path $Neo4jHome 'bin\neo4j.bat'
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
    throw 'Neo4j launcher is missing'
}

$client = [System.Net.Sockets.TcpClient]::new()
try {
    $connect = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
    if ($connect.AsyncWaitHandle.WaitOne(750)) {
        try {
            $client.EndConnect($connect)
            Write-Output 'already_running'
            return
        } catch [System.Net.Sockets.SocketException] {
            # The existing process is not listening; start below.
        }
    }
} finally {
    $client.Close()
}

Start-Process -FilePath $launcher -ArgumentList 'console' -WorkingDirectory $Neo4jHome -WindowStyle Hidden
Write-Output 'start_requested'
