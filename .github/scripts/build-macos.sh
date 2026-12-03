#!/usr/bin/env bash
# 构建一个 macOS 架构的 BiliDown.app，并产出 zip + sha256。
#
# 用法：
#   bash .github/scripts/build-macos.sh <arm64|x86_64> [python]
#
# 版本来源优先级：BILIDOWN_VERSION > v* tag > pyproject.toml。
# 需在仓库根目录运行（脚本会自行 cd 到仓库根）。
set -euo pipefail

arch="${1:?usage: build-macos.sh <arm64|x86_64> [python]}"
python="${2:-python}"

case "$arch" in
  arm64 | x86_64) ;;
  *)
    echo "unsupported macOS architecture: $arch" >&2
    exit 2
    ;;
esac

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

version="${BILIDOWN_VERSION:-}"
if [[ -z "$version" ]]; then
  if [[ "${GITHUB_REF_TYPE:-}" == "tag" && "${GITHUB_REF_NAME:-}" == v* ]]; then
    version="${GITHUB_REF_NAME#v}"
  else
    version="$("$python" -c 'import pathlib, re; text = pathlib.Path("pyproject.toml").read_text(encoding="utf-8"); m = re.search(r"(?m)^version\s*=\s*\"([^\"]+)\"", text); print(m.group(1) if m else "0.1.0")')"
  fi
fi
export BILIDOWN_VERSION="$version"
if [[ -n "${GITHUB_ENV:-}" ]]; then
  echo "BILIDOWN_VERSION=$version" >>"$GITHUB_ENV"
fi

echo "==> Building macOS $arch bundle (BiliDown $version)"

echo "==> Provisioning static ffmpeg"
mkdir -p tools/ffmpeg
"$python" -c 'import shutil, imageio_ffmpeg; src = imageio_ffmpeg.get_ffmpeg_exe(); shutil.copy2(src, "tools/ffmpeg/ffmpeg"); print("ffmpeg from:", src)'
chmod +x tools/ffmpeg/ffmpeg
./tools/ffmpeg/ffmpeg -version > /tmp/bilidown-ffmpeg-version.txt
head -n 2 /tmp/bilidown-ffmpeg-version.txt

ffmpeg_archs="$(lipo -archs tools/ffmpeg/ffmpeg)"
case " $ffmpeg_archs " in
  *" $arch "*) ;;
  *)
    echo "ffmpeg architecture mismatch: expected $arch, got: $ffmpeg_archs" >&2
    exit 1
    ;;
esac

echo "==> Running PyInstaller"
"$python" -m PyInstaller bilidown-macos.spec --noconfirm

app="dist/BiliDown.app"
if [[ ! -d "$app" ]]; then
  echo "bundle not found: $app" >&2
  exit 1
fi

echo "==> Ad-hoc codesigning"
codesign --force --deep --sign - "$app"

echo "==> Verifying bundle"
exe="$app/Contents/MacOS/BiliDown"
if [[ ! -x "$exe" ]]; then
  echo "bundle executable not found: $exe" >&2
  exit 1
fi
exe_archs="$(lipo -archs "$exe")"
case " $exe_archs " in
  *" $arch "*) ;;
  *)
    echo "bundle architecture mismatch: expected $arch, got: $exe_archs" >&2
    exit 1
    ;;
esac

bundled_ffmpeg="$(find "$app/Contents" -type f -path '*/tools/ffmpeg/ffmpeg' -print -quit)"
if [[ -z "$bundled_ffmpeg" ]]; then
  echo "bundled ffmpeg not found inside $app" >&2
  exit 1
fi
static_index="$(find "$app/Contents" -type f -path '*/bilidown/web/static/index.html' -print -quit)"
if [[ -z "$static_index" ]]; then
  echo "bundled web assets not found inside $app" >&2
  exit 1
fi
plist_version="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")"
if [[ "$plist_version" != "$version" ]]; then
  echo "Info.plist version mismatch: expected $version, got $plist_version" >&2
  exit 1
fi
codesign --verify --deep --verbose=1 "$app"

echo "==> Packaging"
zip_name="BiliDown-macOS-${arch}.zip"
ditto -c -k --sequesterRsrc --keepParent "$app" "dist/$zip_name"
(cd dist && shasum -a 256 "$zip_name" >"$zip_name.sha256")
echo "Artifacts: dist/$zip_name, dist/$zip_name.sha256"
