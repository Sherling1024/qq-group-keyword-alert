# 生成 packaging\app.ico（橙底白色铃铛），用 Windows 自带 System.Drawing 绘制。
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

$packDir = $PSScriptRoot
$tmp = Join-Path $env:TEMP ("qqalert-icon-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null

function Draw-Icon([int]$size, [string]$path) {
    $bmp = New-Object System.Drawing.Bitmap($size, $size)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.Clear([System.Drawing.Color]::Transparent)

    $s = $size / 256.0
    # 圆角橙色底
    $rect = New-Object System.Drawing.RectangleF(8*$s, 8*$s, 240*$s, 240*$s)
    $radius = 52*$s
    $d = $radius * 2
    $pathGeo = New-Object System.Drawing.Drawing2D.GraphicsPath
    $pathGeo.AddArc($rect.X, $rect.Y, $d, $d, 180, 90)
    $pathGeo.AddArc($rect.Right - $d, $rect.Y, $d, $d, 270, 90)
    $pathGeo.AddArc($rect.Right - $d, $rect.Bottom - $d, $d, $d, 0, 90)
    $pathGeo.AddArc($rect.X, $rect.Bottom - $d, $d, $d, 90, 90)
    $pathGeo.CloseFigure()
    $orange = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 249, 115, 22))
    $g.FillPath($orange, $pathGeo)

    $white = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::White)
    # 铃铛主体：圆顶 + 下摆
    $bell = New-Object System.Drawing.Drawing2D.GraphicsPath
    $bell.AddArc(78*$s, 62*$s, 100*$s, 100*$s, 180, 180)
    $bell.AddLine(178*$s, 112*$s, 190*$s, 168*$s)
    $bell.AddArc(62*$s, 150*$s, 132*$s, 52*$s, 0, 180)
    $bell.AddLine(62*$s, 176*$s, 78*$s, 112*$s)
    $bell.CloseFigure()
    $g.FillPath($white, $bell)
    # 顶部小圆
    $g.FillEllipse($white, 118*$s, 48*$s, 20*$s, 20*$s)
    # 铃舌
    $g.FillEllipse($white, 108*$s, 198*$s, 40*$s, 30*$s)
    # 两侧声波
    $pen = New-Object System.Drawing.Pen([System.Drawing.Color]::White, [Math]::Max(2.0, 10*$s))
    $pen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $pen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $g.DrawArc($pen, 28*$s, 98*$s, 40*$s, 60*$s, 120, 120)
    $g.DrawArc($pen, 188*$s, 98*$s, 40*$s, 60*$s, -60, 120)

    $g.Dispose()
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
}

$sizes = @(16, 24, 32, 48, 64, 128, 256)
foreach ($s in $sizes) { Draw-Icon $s (Join-Path $tmp "i$s.png") }

# 用 Python 把多张 PNG 封装成 ICO
$py = @"
import struct, sys
from pathlib import Path
tmp = Path(sys.argv[1]); out = Path(sys.argv[2])
sizes = [16, 24, 32, 48, 64, 128, 256]
blobs = [(s, (tmp / f'i{s}.png').read_bytes()) for s in sizes]
header = struct.pack('<HHH', 0, 1, len(blobs))
offset = 6 + 16 * len(blobs)
entries = b''
for s, data in blobs:
    w = 0 if s >= 256 else s
    entries += struct.pack('<BBBBHHII', w, w, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
out.write_bytes(header + entries + b''.join(d for _, d in blobs))
"@
$pyPath = Join-Path $tmp "pack.py"
Set-Content -Path $pyPath -Value $py -Encoding UTF8
& py -3 $pyPath $tmp (Join-Path $packDir "app.ico")
if ($LASTEXITCODE -ne 0) { throw "封装 ico 失败" }
Remove-Item -Recurse -Force $tmp
Write-Host "OK: $(Join-Path $packDir 'app.ico')"
