param(
  [Parameter(Mandatory)][string]$RunDir,
  [Parameter(Mandatory)][string]$QgisBin
)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
$root=(Resolve-Path -LiteralPath $RunDir).Path
$caseScript=Join-Path $PSScriptRoot 'gis_case.py'
$env:QT_QPA_PLATFORM='offscreen'
$env:QGIS_CUSTOM_CONFIG_PATH=Join-Path $root 'qgis-profile'
$process=Join-Path $QgisBin 'qgis_process-qgis-ltr.bat'
$py=Join-Path $QgisBin 'python-qgis-ltr.bat'
$i=Join-Path $root 'input'; $o=Join-Path $root 'output'; $l=Join-Path $root 'logs'
if(Test-Path -LiteralPath $o){throw "Output already exists; use a fresh run directory."}
New-Item -ItemType Directory -Force $o,$l > $null
function Run($step,$exe,$argv) {
  $log=Join-Path $l "$step.log"
  @(@{executable=$exe;args=$argv} | ConvertTo-Json -Compress; "started: $(Get-Date -Format o)") | Set-Content $log
  $timer=[Diagnostics.Stopwatch]::StartNew()
  & $exe @argv 2>&1 | Add-Content $log
  $rc=$LASTEXITCODE
  "exit=$rc seconds=$($timer.Elapsed.TotalSeconds)" | Add-Content $log
  "$step exit=$rc"
  if($rc -ne 0){Get-Content $log -Tail 12; throw "$step failed"}
}
function Step($name,$algorithm,$params) { Run $name $process (@('run',$algorithm,'--') + $params) }
Expand-Archive (Join-Path $i 'roads.zip') (Join-Path $i 'roads') -Force
Step '03a-collision-crs' 'native:reprojectlayer' @("INPUT=$i/collisions.geojson",'TARGET_CRS=EPSG:26910',"OUTPUT=$o/collisions-utm.gpkg")
Step '03b-buffer' 'native:buffer' @("INPUT=$o/collisions-utm.gpkg",'DISTANCE=250','SEGMENTS=24','DISSOLVE=false',"OUTPUT=$o/buffers.gpkg")
Step '04a-clip' 'native:clip' @("INPUT=$o/buffers.gpkg","OVERLAY=$i/districts.geojson","OUTPUT=$o/clip.gpkg")
Step '04b-intersection' 'native:intersection' @("INPUT=$o/buffers.gpkg","OVERLAY=$i/districts.geojson",'OVERLAY_FIELDS=sup_dist',"OUTPUT=$o/intersection.gpkg")
Step '05-roads-crs' 'native:reprojectlayer' @("INPUT=$i/roads/tl_2025_06075_roads.shp",'TARGET_CRS=EPSG:26910',"OUTPUT=$o/roads-utm.gpkg")
Run '08a-origin' $py @($caseScript,'origin',$root)
$origin=(Get-Content (Join-Path $o 'origin.txt') -Raw).Trim()
$network = @{project_path="$o/network-context.qgz";ellipsoid='NONE';inputs=@{
  INPUT="$o/roads-utm.gpkg"; STRATEGY=0; TOLERANCE=0; TRAVEL_COST2=1000; POINT_TOLERANCE=1
  START_POINT=$origin; OUTPUT_LINES="$o/reachable.gpkg"; OUTPUT="$o/reachable-nodes.gpkg"
}}
$netLog=Join-Path $l '08b-network.log'
$job=$network | ConvertTo-Json -Compress -Depth 5
@("$process run native:serviceareafrompoint -", $job) | Set-Content $netLog
$timer=[Diagnostics.Stopwatch]::StartNew()
$job | & $process run native:serviceareafrompoint - 2>&1 | Add-Content $netLog
$rc=$LASTEXITCODE
"exit=$rc seconds=$($timer.Elapsed.TotalSeconds)" | Add-Content $netLog
"08b-network exit=$rc"
if($rc -ne 0){Get-Content $netLog -Tail 12; throw 'network failed'}
try {
  # Qt's offscreen backend lacks working fonts on this Windows QGIS build.
  # PyQGIS uses the native backend without opening a QGIS Desktop window.
  $env:QT_QPA_PLATFORM='windows'
  Run '09-10-map-project' $py @($caseScript,'map',$root)
} finally {
  $env:QT_QPA_PLATFORM='offscreen'
}
Run '06-07-rasters' $py @($caseScript,'rasters',$root)
Run 'verify' $py @($caseScript,'verify',$root)
